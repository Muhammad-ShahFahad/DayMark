"""Usernames, and how two students relate: friends, requests, and blocks.

Students are addressed by username everywhere in this API; ids and emails
are never shown to other students.
"""

import re
import secrets

from fastapi import HTTPException, status
from sqlalchemy import Select, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Friendship, User, UserBlock
from app.schemas import PersonSummary, Relationship
from app.social.avatars import avatar_url

# --- Usernames -------------------------------------------------------------


def _username_base(full_name: str) -> str:
    words = re.findall(r"[a-z0-9]+", full_name.lower())
    base = "_".join(words)[:20].strip("_")
    return base if len(base) >= 3 else f"student{base}"[:20]


def ensure_username(db: Session, user: User) -> str:
    """Give the user a username the first time one is needed."""
    if user.username:
        return user.username
    base = _username_base(user.full_name)
    candidates = [base] + [f"{base}_{secrets.randbelow(10_000):04d}" for _ in range(8)]
    for candidate in candidates:
        taken = db.scalar(select(User.id).where(User.username == candidate))
        if taken is None:
            user.username = candidate
            try:
                db.commit()
            except IntegrityError:
                # Another request claimed it at the same moment; try the next one.
                db.rollback()
                continue
            return candidate
    user.username = f"student_{secrets.token_hex(6)}"
    db.commit()
    return user.username


# --- Relationships ----------------------------------------------------------


def pair(a: int, b: int) -> tuple[int, int]:
    """A friendship row stores the lower user id first."""
    return (a, b) if a < b else (b, a)


def get_friendship(db: Session, a: int, b: int) -> Friendship | None:
    low, high = pair(a, b)
    return db.scalar(
        select(Friendship).where(
            Friendship.user_low_id == low,
            Friendship.user_high_id == high,
        )
    )


def friend_ids_query(user_id: int) -> Select:
    """Ids of the user's accepted friends, usable inside an IN clause."""
    as_low = select(Friendship.user_high_id).where(
        Friendship.user_low_id == user_id,
        Friendship.status == "accepted",
    )
    as_high = select(Friendship.user_low_id).where(
        Friendship.user_high_id == user_id,
        Friendship.status == "accepted",
    )
    return as_low.union(as_high)


def friend_ids(db: Session, user_id: int) -> set[int]:
    return set(db.scalars(friend_ids_query(user_id)).all())


def blocked_either_way_query(user_id: int) -> Select:
    """Ids of students the user blocked or who blocked the user."""
    blocked = select(UserBlock.blocked_id).where(UserBlock.blocker_id == user_id)
    blocked_by = select(UserBlock.blocker_id).where(UserBlock.blocked_id == user_id)
    return blocked.union(blocked_by)


def has_blocked(db: Session, blocker_id: int, blocked_id: int) -> bool:
    return (
        db.scalar(
            select(UserBlock.id).where(
                UserBlock.blocker_id == blocker_id,
                UserBlock.blocked_id == blocked_id,
            )
        )
        is not None
    )


def relationship_between(db: Session, viewer: User, other: User) -> Relationship:
    if viewer.id == other.id:
        return "self"
    if has_blocked(db, viewer.id, other.id):
        return "blocked"
    friendship = get_friendship(db, viewer.id, other.id)
    if friendship is None:
        return "none"
    if friendship.status == "accepted":
        return "friends"
    return "request_sent" if friendship.requester_id == viewer.id else "request_received"


def find_visible_user(db: Session, viewer: User, username: str) -> User:
    """Look up a student by username; anyone who blocked the viewer is hidden.

    Students the viewer blocked are still found, so they can be unblocked.
    """
    user = db.scalar(select(User).where(User.username == username.lower()))
    if user is None or (
        user.id != viewer.id and has_blocked(db, user.id, viewer.id)
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student not found.",
        )
    return user


def mutual_friend_count(db: Session, a: int, b: int) -> int:
    if a == b:
        return 0
    return len(friend_ids(db, a) & friend_ids(db, b))


def person_summary(
    db: Session,
    viewer: User,
    person: User,
    reason: str | None = None,
    mutual: int | None = None,
) -> PersonSummary:
    return PersonSummary(
        username=ensure_username(db, person),
        full_name=person.full_name,
        university=person.university,
        relationship=relationship_between(db, viewer, person),
        mutual_friend_count=(
            mutual if mutual is not None else mutual_friend_count(db, viewer.id, person.id)
        ),
        reason=reason,
        avatar_url=avatar_url(db, person),
    )
