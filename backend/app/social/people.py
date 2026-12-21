"""Finding other students and viewing their profiles."""

from collections import Counter

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import Friendship, Subject, User, UserAvatar
from app.schemas import PersonSummary, ProfileCourse, ProfileView, Relationship
from app.social.avatars import avatar_url
from app.social.course_codes import normalize_course_code, normalized_code_column
from app.social.relationships import (
    blocked_either_way_query,
    ensure_username,
    find_visible_user,
    friend_ids,
    mutual_friend_count,
    person_summary,
    relationship_between,
)

router = APIRouter()

SEARCH_LIMIT = 20
SUGGESTION_LIMIT = 10


# /people/search and /people/suggestions are declared before
# /people/{username}, so those words are never read as usernames.
@router.get("/people/search", response_model=list[PersonSummary])
def search_people(
    q: str = Query(min_length=2, max_length=80),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    term = q.strip().lstrip("@").lower()
    if len(term) < 2:
        return []
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    people = db.scalars(
        select(User)
        .where(
            User.id != current_user.id,
            User.id.not_in(blocked_either_way_query(current_user.id)),
            or_(
                User.username.like(f"{escaped}%", escape="\\"),
                func.lower(User.full_name).like(f"%{escaped}%", escape="\\"),
            ),
        )
        .order_by(User.full_name)
        .limit(SEARCH_LIMIT)
    ).all()
    return [person_summary(db, current_user, person) for person in people]


@router.get("/people/suggestions", response_model=list[PersonSummary])
def suggest_people(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Friends of friends, classmates by course code, and the same university."""
    me = current_user.id
    excluded = {me}
    excluded.update(db.scalars(blocked_either_way_query(me)).all())
    for friendship in db.scalars(
        select(Friendship).where(
            or_(Friendship.user_low_id == me, Friendship.user_high_id == me)
        )
    ):
        excluded.add(friendship.user_low_id)
        excluded.add(friendship.user_high_id)

    mutual: Counter[int] = Counter()
    my_friends = friend_ids(db, me)
    if my_friends:
        for friendship in db.scalars(
            select(Friendship).where(
                Friendship.status == "accepted",
                or_(
                    Friendship.user_low_id.in_(my_friends),
                    Friendship.user_high_id.in_(my_friends),
                ),
            )
        ):
            for person, via in (
                (friendship.user_low_id, friendship.user_high_id),
                (friendship.user_high_id, friendship.user_low_id),
            ):
                if via in my_friends and person not in excluded:
                    mutual[person] += 1

    shared_courses: dict[int, set[str]] = {}
    my_codes = {
        normalize_course_code(code): code
        for code in db.scalars(select(Subject.code).where(Subject.user_id == me))
        if normalize_course_code(code)
    }
    if my_codes:
        rows = db.execute(
            select(Subject.user_id, normalized_code_column(Subject.code))
            .where(
                Subject.user_id.not_in(excluded),
                normalized_code_column(Subject.code).in_(list(my_codes)),
            )
            .limit(500)
        ).all()
        for user_id, code in rows:
            shared_courses.setdefault(user_id, set()).add(my_codes[code])

    same_university: set[int] = set()
    if current_user.university:
        same_university = set(
            db.scalars(
                select(User.id)
                .where(
                    User.id.not_in(excluded),
                    func.lower(func.trim(User.university))
                    == current_user.university.strip().lower(),
                )
                .limit(100)
            ).all()
        )

    candidates = set(mutual) | set(shared_courses) | same_university
    ranked = sorted(
        candidates,
        key=lambda person: (
            mutual[person] * 3
            + len(shared_courses.get(person, ())) * 2
            + (1 if person in same_university else 0)
        ),
        reverse=True,
    )[:SUGGESTION_LIMIT]

    users = {user.id: user for user in db.scalars(select(User).where(User.id.in_(ranked)))}
    suggestions = []
    for person in ranked:
        if mutual[person]:
            count = mutual[person]
            reason = f"{count} mutual friend{'s' if count != 1 else ''}"
        elif person in shared_courses:
            reason = "Also takes " + ", ".join(sorted(shared_courses[person])[:2])
        else:
            reason = "Same university"
        suggestions.append(
            person_summary(db, current_user, users[person], reason, mutual[person])
        )
    return suggestions


def _can_see_full_profile(relationship: Relationship, person: User) -> bool:
    return (
        relationship in ("self", "friends")
        or person.profile_visibility == "public"
    )


@router.get("/people/{username}", response_model=ProfileView)
def view_profile(
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    # Imported here to avoid a circular import: sharing uses these helpers.
    from app.sharing import shared_documents_for_owner

    person = find_visible_user(db, current_user, username)
    relationship = relationship_between(db, current_user, person)
    full_view = _can_see_full_profile(relationship, person) and relationship != "blocked"

    profile = ProfileView(
        username=ensure_username(db, person),
        full_name=person.full_name,
        university=person.university,
        relationship=relationship,
        full_view=full_view,
        friend_count=len(friend_ids(db, person.id)),
        mutual_friend_count=mutual_friend_count(db, current_user.id, person.id),
        avatar_url=avatar_url(db, person),
    )
    if full_view:
        profile.bio = person.bio
        profile.program = person.program
        profile.courses = [
            ProfileCourse(name=subject.name, code=subject.code)
            for subject in db.scalars(
                select(Subject).where(Subject.user_id == person.id).order_by(Subject.name)
            )
        ]
    if relationship != "blocked":
        # Document visibility is checked separately from profile visibility.
        profile.shared_documents = shared_documents_for_owner(db, current_user, person)
    return profile


@router.get("/people/{username}/avatar")
def get_avatar(
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """A student's picture. Anyone who can find the student may see it, like
    their name; students who blocked the viewer are hidden."""
    person = find_visible_user(db, current_user, username)
    avatar = db.get(UserAvatar, person.id)
    if avatar is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No profile picture.",
        )
    return Response(
        content=avatar.image,
        media_type="image/jpeg",
        headers={
            # The URL carries a version, so a cached copy is never stale.
            "Cache-Control": "private, max-age=604800, immutable",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/people/{username}/friends", response_model=list[PersonSummary])
def list_profile_friends(
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    person = find_visible_user(db, current_user, username)
    relationship = relationship_between(db, current_user, person)
    if relationship == "blocked" or not _can_see_full_profile(relationship, person):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only friends can see this student's friends.",
        )
    hidden = set(db.scalars(blocked_either_way_query(current_user.id)).all())
    ids = [uid for uid in friend_ids(db, person.id) if uid not in hidden]
    friends = db.scalars(
        select(User).where(User.id.in_(ids)).order_by(User.full_name)
    ).all()
    return [person_summary(db, current_user, friend) for friend in friends]
