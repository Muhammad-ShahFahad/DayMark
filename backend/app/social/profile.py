"""The signed-in student's own profile and profile picture."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import User, UserAvatar
from app.rate_limit import DAY, limit_by_user
from app.schemas import MyProfileResponse, ProfileUpdate
from app.social.avatars import MAX_AVATAR_UPLOAD_BYTES, avatar_url, process_avatar
from app.social.relationships import ensure_username

router = APIRouter()


def _my_profile(db: Session, user: User) -> MyProfileResponse:
    ensure_username(db, user)
    profile = MyProfileResponse.model_validate(user)
    profile.avatar_url = avatar_url(db, user)
    return profile


@router.get("/profile", response_model=MyProfileResponse)
def get_my_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return _my_profile(db, current_user)


@router.patch("/profile", response_model=MyProfileResponse)
def update_my_profile(
    update: ProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    values = update.model_dump(exclude_unset=True)
    for required in ("username", "profile_visibility"):
        if required in values and values[required] is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{required.replace('_', ' ').capitalize()} cannot be empty.",
            )

    new_username = values.get("username")
    if new_username and new_username != current_user.username:
        taken = db.scalar(
            select(User.id).where(
                User.username == new_username,
                User.id != current_user.id,
            )
        )
        if taken is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="That username is taken.",
            )

    for field, value in values.items():
        setattr(current_user, field, value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="That username is taken.",
        ) from exc
    db.refresh(current_user)
    return _my_profile(db, current_user)


@router.put(
    "/profile/avatar",
    response_model=MyProfileResponse,
    dependencies=[Depends(limit_by_user("avatar-upload", 30, DAY))],
)
def upload_avatar(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    content = file.file.read(MAX_AVATAR_UPLOAD_BYTES + 1)
    if len(content) > MAX_AVATAR_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Profile pictures must be 5 MB or smaller.",
        )
    image = process_avatar(content)
    avatar = db.get(UserAvatar, current_user.id)
    now = datetime.now(timezone.utc)
    if avatar is None:
        db.add(UserAvatar(user_id=current_user.id, image=image, updated_at=now))
    else:
        avatar.image = image
        avatar.updated_at = now
    db.commit()
    return _my_profile(db, current_user)


@router.delete("/profile/avatar", response_model=MyProfileResponse)
def remove_avatar(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    avatar = db.get(UserAvatar, current_user.id)
    if avatar is not None:
        db.delete(avatar)
        db.commit()
    return _my_profile(db, current_user)
