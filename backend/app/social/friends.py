"""Friends and friend requests."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import Friendship, User
from app.rate_limit import DAY, limit_by_user
from app.schemas import (
    FriendRequestCreate,
    FriendRequestResult,
    FriendRequestsResponse,
    PersonSummary,
)
from app.social.relationships import (
    find_visible_user,
    friend_ids_query,
    get_friendship,
    has_blocked,
    pair,
    person_summary,
    relationship_between,
)

router = APIRouter()


@router.get("/friends", response_model=list[PersonSummary])
def list_friends(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    friends = db.scalars(
        select(User)
        .where(User.id.in_(friend_ids_query(current_user.id)))
        .order_by(User.full_name)
    ).all()
    return [person_summary(db, current_user, friend) for friend in friends]


@router.get("/friends/requests", response_model=FriendRequestsResponse)
def list_friend_requests(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    me = current_user.id
    pending = db.scalars(
        select(Friendship)
        .where(
            Friendship.status == "pending",
            or_(Friendship.user_low_id == me, Friendship.user_high_id == me),
        )
        .order_by(Friendship.created_at.desc())
    ).all()
    other_ids = [
        f.user_high_id if f.user_low_id == me else f.user_low_id for f in pending
    ]
    people = {u.id: u for u in db.scalars(select(User).where(User.id.in_(other_ids)))}
    incoming, outgoing = [], []
    for friendship, other_id in zip(pending, other_ids):
        summary = person_summary(db, current_user, people[other_id])
        (outgoing if friendship.requester_id == me else incoming).append(summary)
    return FriendRequestsResponse(incoming=incoming, outgoing=outgoing)


@router.get("/friends/requests/count")
def count_incoming_requests(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    me = current_user.id
    count = db.scalar(
        select(func.count(Friendship.id)).where(
            Friendship.status == "pending",
            Friendship.requester_id != me,
            or_(Friendship.user_low_id == me, Friendship.user_high_id == me),
        )
    )
    return {"incoming": count or 0}


@router.post(
    "/friends/requests",
    response_model=FriendRequestResult,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_by_user("friend-request", 60, DAY))],
)
def send_friend_request(
    request: FriendRequestCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    person = find_visible_user(db, current_user, request.username)
    if person.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="You cannot add yourself as a friend.",
        )
    if has_blocked(db, current_user.id, person.id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Unblock this student before sending a friend request.",
        )

    friendship = get_friendship(db, current_user.id, person.id)
    if friendship is not None:
        if friendship.status == "accepted":
            return FriendRequestResult(relationship="friends")
        if friendship.requester_id == current_user.id:
            return FriendRequestResult(relationship="request_sent")
        # They already asked us: sending a request back accepts theirs.
        friendship.status = "accepted"
        friendship.accepted_at = datetime.now(timezone.utc)
        db.commit()
        return FriendRequestResult(relationship="friends")

    low, high = pair(current_user.id, person.id)
    db.add(
        Friendship(
            user_low_id=low,
            user_high_id=high,
            requester_id=current_user.id,
            status="pending",
        )
    )
    try:
        db.commit()
    except IntegrityError:
        # A request between the pair was created at the same moment.
        db.rollback()
        return FriendRequestResult(
            relationship=relationship_between(db, current_user, person)
        )
    return FriendRequestResult(relationship="request_sent")


def _pending_request(db: Session, me: User, other: User, *, sent_by_me: bool) -> Friendship:
    friendship = get_friendship(db, me.id, other.id)
    requester = me.id if sent_by_me else other.id
    if (
        friendship is None
        or friendship.status != "pending"
        or friendship.requester_id != requester
    ):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Friend request not found.",
        )
    return friendship


@router.post("/friends/requests/{username}/accept", response_model=FriendRequestResult)
def accept_friend_request(
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    person = find_visible_user(db, current_user, username)
    friendship = _pending_request(db, current_user, person, sent_by_me=False)
    friendship.status = "accepted"
    friendship.accepted_at = datetime.now(timezone.utc)
    db.commit()
    return FriendRequestResult(relationship="friends")


@router.post("/friends/requests/{username}/decline", status_code=status.HTTP_204_NO_CONTENT)
def decline_friend_request(
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    person = find_visible_user(db, current_user, username)
    db.delete(_pending_request(db, current_user, person, sent_by_me=False))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/friends/requests/{username}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_friend_request(
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    person = find_visible_user(db, current_user, username)
    db.delete(_pending_request(db, current_user, person, sent_by_me=True))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/friends/{username}", status_code=status.HTTP_204_NO_CONTENT)
def remove_friend(
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    person = find_visible_user(db, current_user, username)
    friendship = get_friendship(db, current_user.id, person.id)
    if friendship is None or friendship.status != "accepted":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="You are not friends with this student.",
        )
    db.delete(friendship)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
