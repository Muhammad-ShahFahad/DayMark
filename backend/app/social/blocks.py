"""Blocking students: a block hides each student from the other and ends
any friendship between them."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import User, UserBlock
from app.schemas import BlockCreate, PersonSummary
from app.social.relationships import (
    find_visible_user,
    get_friendship,
    has_blocked,
    person_summary,
)

router = APIRouter()


@router.get("/blocks", response_model=list[PersonSummary])
def list_blocks(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    blocked = db.scalars(
        select(User)
        .join(UserBlock, UserBlock.blocked_id == User.id)
        .where(UserBlock.blocker_id == current_user.id)
        .order_by(User.full_name)
    ).all()
    return [person_summary(db, current_user, person, mutual=0) for person in blocked]


@router.post("/blocks", status_code=status.HTTP_204_NO_CONTENT)
def block_person(
    request: BlockCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    person = find_visible_user(db, current_user, request.username)
    if person.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="You cannot block yourself.",
        )
    friendship = get_friendship(db, current_user.id, person.id)
    if friendship is not None:
        db.delete(friendship)
    if not has_blocked(db, current_user.id, person.id):
        db.add(UserBlock(blocker_id=current_user.id, blocked_id=person.id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # Already blocked by a concurrent request.
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/blocks/{username}", status_code=status.HTTP_204_NO_CONTENT)
def unblock_person(
    username: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    person = find_visible_user(db, current_user, username)
    block = db.scalar(
        select(UserBlock).where(
            and_(
                UserBlock.blocker_id == current_user.id,
                UserBlock.blocked_id == person.id,
            )
        )
    )
    if block is not None:
        db.delete(block)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
