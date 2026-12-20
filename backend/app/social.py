"""Student profiles, friendships, blocking, and reports.

Students are addressed by username everywhere in this API; ids and emails
are never shown to other students.
"""

import io
import re
import secrets
from collections import Counter
from datetime import datetime, timezone

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import get_current_user
from app.models import (
    Friendship,
    Report,
    Subject,
    SubjectDocument,
    User,
    UserAvatar,
    UserBlock,
)
from app.rate_limit import DAY, limit_by_user
from app.schemas import (
    BlockCreate,
    FriendRequestCreate,
    FriendRequestResult,
    FriendRequestsResponse,
    MyProfileResponse,
    PersonSummary,
    ProfileCourse,
    ProfileUpdate,
    ProfileView,
    Relationship,
    ReportCreate,
)

router = APIRouter(prefix="/api/social", tags=["social"])

SEARCH_LIMIT = 20
SUGGESTION_LIMIT = 10

AVATAR_SIZE = 256
MAX_AVATAR_UPLOAD_BYTES = 5 * 1024 * 1024
# Refuse decompression bombs: a small file that expands to a huge image.
MAX_AVATAR_PIXELS = 40_000_000


# --- Profile pictures -------------------------------------------------------


def avatar_url(db: Session, user: User) -> str | None:
    """API path of the user's picture; the version changes on every upload,
    so browsers may cache each version for a long time."""
    updated_at = db.scalar(
        select(UserAvatar.updated_at).where(UserAvatar.user_id == user.id)
    )
    if updated_at is None or not user.username:
        return None
    return f"/api/social/people/{user.username}/avatar?v={int(updated_at.timestamp())}"


def process_avatar(content: bytes) -> bytes:
    """Validate an uploaded image and re-encode it as a square JPEG.

    Re-encoding drops EXIF data (such as GPS location) and anything else
    embedded in the original file.
    """
    invalid = HTTPException(
        status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        detail="Upload a JPG, PNG, or WebP image.",
    )
    try:
        with Image.open(io.BytesIO(content)) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise invalid
            if image.width * image.height > MAX_AVATAR_PIXELS:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="That image is too large. Use one under 40 megapixels.",
                )
            image = ImageOps.exif_transpose(image)
            if image.mode in ("RGBA", "LA", "P"):
                # Put transparent pictures on white rather than black.
                image = image.convert("RGBA")
                background = Image.new("RGB", image.size, (255, 255, 255))
                background.paste(image, mask=image.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            square = ImageOps.fit(
                image, (AVATAR_SIZE, AVATAR_SIZE), Image.Resampling.LANCZOS
            )
            output = io.BytesIO()
            square.save(output, format="JPEG", quality=85, optimize=True)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise invalid from exc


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


def normalize_course_code(code: str | None) -> str | None:
    if not code:
        return None
    normalized = re.sub(r"[\s\-_.]", "", code).upper()
    return normalized or None


def normalized_code_column(column):
    """SQL version of normalize_course_code, for SQLite and PostgreSQL."""
    expression = func.upper(column)
    for character in (" ", "-", "_", "."):
        expression = func.replace(expression, character, "")
    return expression


# --- Relationships ----------------------------------------------------------


def _pair(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def get_friendship(db: Session, a: int, b: int) -> Friendship | None:
    low, high = _pair(a, b)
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


# --- My profile -------------------------------------------------------------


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


# --- Viewing people ---------------------------------------------------------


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


# --- Friends ----------------------------------------------------------------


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

    low, high = _pair(current_user.id, person.id)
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


# --- Blocking ---------------------------------------------------------------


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


# --- Reports ----------------------------------------------------------------


@router.post(
    "/reports",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(limit_by_user("report", 20, DAY))],
)
def create_report(
    report: ReportCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from app.sharing import get_visible_document

    if report.target_type == "user":
        person = find_visible_user(db, current_user, report.target)
        if person.id == current_user.id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="You cannot report yourself.",
            )
        target_id = person.id
    else:
        if not report.target.isdigit():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found.",
            )
        document: SubjectDocument = get_visible_document(
            db, current_user, int(report.target)
        )
        if document.owner_id == current_user.id:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="You cannot report your own document.",
            )
        target_id = document.id

    db.add(
        Report(
            reporter_id=current_user.id,
            target_type=report.target_type,
            target_id=target_id,
            reason=report.reason,
            details=report.details,
            status="open",
        )
    )
    db.commit()
    return {"detail": "Thanks. The report was sent for review."}
