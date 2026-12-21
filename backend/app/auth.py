import hashlib
import hmac
import jwt
import math
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import JSONResponse
from jwt import PyJWKClient
from jwt.exceptions import InvalidTokenError, PyJWKClientConnectionError, PyJWKClientError
from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.cache import invalidate_user_cache
from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.email_service import ensure_email_delivery_configured, send_verification_code
from app.library.cleanup import delete_document_reactions, remove_stored_files
from app.rate_limit import (
    DAY,
    HOUR,
    MINUTE,
    enforce_rate_limit,
    limit_by_ip,
)
from app.models import (
    ChatConversation,
    ChatMessage,
    Deadline,
    DocumentLike,
    EmailVerification,
    Friendship,
    GeneratedArtifact,
    Report,
    SavedDocument,
    Semester,
    Subject,
    SubjectAssessment,
    SubjectDocument,
    SubjectDocumentChunk,
    User,
    UserAvatar,
    UserBlock,
)
from app.schemas import (
    EmailResendRequest,
    EmailVerificationRequest,
    GoogleCredentialRequest,
    LoginRequest,
    UserCreate,
    UserResponse,
)
from app.security import (
    create_access_token,
    hash_password,
    session_cookie,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["authentication"])
google_jwks_client = PyJWKClient(
    "https://www.googleapis.com/oauth2/v3/certs",
    timeout=5,
)
VERIFICATION_CODE_TTL = timedelta(minutes=10)
VERIFICATION_RESEND_COOLDOWN = timedelta(seconds=60)
VERIFICATION_MAX_ATTEMPTS = 5


@router.get("/google/config")
def get_google_sign_in_config():
    return {"client_id": settings.google_client_id}


@router.post(
    "/register",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(limit_by_ip("register", 10, HOUR))],
)
def register_user(
    user_data: UserCreate,
    db: Session = Depends(get_db),
):
    email = str(user_data.email).lower()
    if not email.endswith("@gmail.com"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Please use a Gmail address ending in @gmail.com.",
        )

    # Each registration sends an email; cap it per address to protect inboxes
    # and the SMTP quota.
    enforce_rate_limit("register:email", email, 5, HOUR)
    ensure_email_delivery_configured()

    existing_user = db.scalar(select(User).where(User.email == email))

    if existing_user:
        pending_verification = db.scalar(
            select(EmailVerification).where(
                EmailVerification.user_id == existing_user.id,
            ),
        )
        if pending_verification is not None and not existing_user.is_verified:
            # An unverified account proves nothing about who created it. Replace
            # its details with this attempt's, so a squatter's password cannot
            # survive the real owner's verification.
            existing_user.full_name = user_data.full_name.strip()
            existing_user.hashed_password = hash_password(user_data.password)
            db.commit()
            sent = _issue_verification_code(
                db,
                existing_user,
                pending_verification,
                allow_cooldown=True,
            )
            detail = (
                "A new verification code was sent to your Gmail address."
                if sent
                else "A verification code was recently sent. Check your Gmail inbox."
            )
            return {"detail": detail, "email": email}

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    new_user = User(
        full_name=user_data.full_name.strip(),
        email=email,
        hashed_password=hash_password(user_data.password),
    )

    db.add(new_user)

    try:
        db.flush()
        _issue_verification_code(db, new_user)
    except IntegrityError as exc:
        # Also handles two registrations for the same email arriving together.
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc

    return {
        "detail": "A six-digit verification code was sent to your Gmail address.",
        "email": email,
    }


@router.post(
    "/verify-email",
    dependencies=[Depends(limit_by_ip("verify-email", 30, 15 * MINUTE))],
)
def verify_email(
    verification_data: EmailVerificationRequest,
    db: Session = Depends(get_db),
):
    email = str(verification_data.email).lower()
    # Resending a code resets its attempt counter, so this per-email cap is
    # what bounds brute-forcing the six-digit code over time.
    enforce_rate_limit("verify-email:email", email, 10, HOUR)
    enforce_rate_limit("verify-email:email-daily", email, 30, DAY)
    user = db.scalar(select(User).where(User.email == email))
    verification = None
    if user is not None:
        verification = db.scalar(
            select(EmailVerification).where(
                EmailVerification.user_id == user.id,
            ),
        )

    if user is None or verification is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No pending email verification was found.",
        )

    if verification.attempts >= VERIFICATION_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many incorrect codes. Request a new verification code.",
        )

    now = datetime.now(timezone.utc)
    if _as_utc(verification.expires_at) <= now:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="That code has expired. Request a new verification code.",
        )

    if not hmac.compare_digest(
        verification.code_hash,
        _hash_verification_code(verification_data.code),
    ):
        verification.attempts += 1
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="That verification code is incorrect.",
        )

    if user.hashed_password is None or not verify_password(
        verification_data.password,
        user.hashed_password,
    ):
        # Someone else registered this email after you did. Make them sign up
        # again instead of activating an account whose password they don't know.
        verification.attempts += 1
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "This sign-up was replaced by a newer registration for this "
                "email. Please register again."
            ),
        )

    db.delete(verification)
    user.is_verified = True
    db.commit()
    return {"detail": "Email verified. You can now log in."}


@router.post(
    "/resend-verification",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(limit_by_ip("resend-verification", 10, HOUR))],
)
def resend_verification_code(
    request: EmailResendRequest,
    db: Session = Depends(get_db),
):
    email = str(request.email).lower()
    if not email.endswith("@gmail.com"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Please use a Gmail address ending in @gmail.com.",
        )

    enforce_rate_limit("resend-verification:email", email, 5, HOUR)
    ensure_email_delivery_configured()

    user = db.scalar(select(User).where(User.email == email))
    if user is not None and not user.is_verified and user.hashed_password is not None:
        verification = db.scalar(
            select(EmailVerification).where(
                EmailVerification.user_id == user.id,
            ),
        )
        if verification is not None:
            _issue_verification_code(db, user, verification)

    return {
        "detail": "If a pending registration exists, a verification code has been sent.",
    }


@router.post(
    "/login",
    response_model=UserResponse,
    dependencies=[Depends(limit_by_ip("login", 30, 5 * MINUTE))],
)
def login_user(
    credentials: LoginRequest,
    db: Session = Depends(get_db),
):
    email = str(credentials.email).lower()
    # Per-account cap: stops password guessing even from many IPs.
    enforce_rate_limit("login:email", email, 10, 15 * MINUTE)

    user = db.scalar(select(User).where(User.email == email))

    if (
        user is None
        or user.hashed_password is None
        or not verify_password(credentials.password, user.hashed_password)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password.",
        )

    pending_verification = db.scalar(
        select(EmailVerification.id).where(
            EmailVerification.user_id == user.id,
        ),
    )
    if pending_verification is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your Gmail address before logging in.",
        )

    return _start_session(user)


@router.post(
    "/google",
    response_model=UserResponse,
    dependencies=[Depends(limit_by_ip("google", 30, 5 * MINUTE))],
)
def google_sign_in(
    credentials: GoogleCredentialRequest,
    db: Session = Depends(get_db),
):
    if not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google sign-in is not configured.",
        )

    try:
        signing_key = google_jwks_client.get_signing_key_from_jwt(
            credentials.credential,
        ).key
        claims = jwt.decode(
            credentials.credential,
            signing_key,
            algorithms=["RS256"],
            audience=settings.google_client_id,
            issuer=["accounts.google.com", "https://accounts.google.com"],
            options={
                "require": [
                    "exp",
                    "iat",
                    "iss",
                    "aud",
                    "sub",
                    "email",
                    "email_verified",
                ],
            },
        )
    except PyJWKClientConnectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google sign-in is temporarily unavailable.",
        ) from exc
    except (InvalidTokenError, PyJWKClientError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Google credential.",
        ) from exc

    if claims.get("email_verified") is not True:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google must verify your email address.",
        )

    try:
        email = str(TypeAdapter(EmailStr).validate_python(claims.get("email"))).lower()
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google did not provide a valid email address.",
        ) from exc

    google_sub_id = claims.get("sub")
    if not isinstance(google_sub_id, str) or not google_sub_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google did not provide a valid account identifier.",
        )

    user = db.scalar(
        select(User).where(User.google_sub_id == google_sub_id),
    )
    if user is None:
        user = db.scalar(select(User).where(User.email == email))
        if user is not None and user.google_sub_id is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email is already linked to a different Google account.",
            )

        if user is None:
            name = claims.get("name")
            if not isinstance(name, str) or not name.strip():
                name = email.split("@", 1)[0]

            user = User(
                full_name=name.strip()[:80],
                email=email,
                hashed_password=None,
                google_sub_id=google_sub_id,
                is_verified=True,
            )
            db.add(user)
        else:
            user.google_sub_id = google_sub_id
            user.is_verified = True

        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Could not link this Google account. Please try again.",
            ) from exc

    pending_verification = db.scalar(
        select(EmailVerification).where(
            EmailVerification.user_id == user.id,
        ),
    )
    if pending_verification is not None:
        # A pending verification means nobody proved they own this inbox when
        # the password was set; Google just did. Drop that password so whoever
        # registered it (possibly an attacker) cannot log in with it.
        db.delete(pending_verification)
        user.hashed_password = None
        user.is_verified = True
        db.commit()

    return _start_session(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def log_out():
    # Page scripts cannot touch the HttpOnly cookie, so the API clears it.
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.headers.append("set-cookie", session_cookie(None))
    return response


@router.get("/me", response_model=UserResponse)
def get_my_account(
    current_user: User = Depends(get_current_user),
):
    return current_user


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_account(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    subject_ids = select(Subject.id).where(Subject.user_id == current_user.id)
    conversation_ids = select(ChatConversation.id).where(
        ChatConversation.student_id == current_user.id
    )
    storage_keys = list(
        db.scalars(
            select(SubjectDocument.storage_key).where(
                SubjectDocument.owner_id == current_user.id
            )
        ).all()
    )
    db.execute(
        delete(SubjectDocumentChunk).where(
            SubjectDocumentChunk.owner_id == current_user.id,
        ),
    )
    # Others' likes and saves of this student's documents, then the
    # student's own likes, saves, friendships, blocks, and reports.
    delete_document_reactions(
        db,
        select(SubjectDocument.id).where(SubjectDocument.owner_id == current_user.id),
    )
    db.execute(delete(DocumentLike).where(DocumentLike.user_id == current_user.id))
    db.execute(delete(SavedDocument).where(SavedDocument.user_id == current_user.id))
    db.execute(
        delete(Friendship).where(
            (Friendship.user_low_id == current_user.id)
            | (Friendship.user_high_id == current_user.id)
        )
    )
    db.execute(
        delete(UserBlock).where(
            (UserBlock.blocker_id == current_user.id)
            | (UserBlock.blocked_id == current_user.id)
        )
    )
    db.execute(delete(Report).where(Report.reporter_id == current_user.id))
    db.execute(
        delete(SubjectDocument).where(SubjectDocument.owner_id == current_user.id),
    )
    db.execute(
        delete(ChatMessage).where(
            ChatMessage.conversation_id.in_(conversation_ids),
        ),
    )
    db.execute(
        delete(GeneratedArtifact).where(
            GeneratedArtifact.student_id == current_user.id,
        ),
    )
    db.execute(
        delete(ChatConversation).where(
            ChatConversation.student_id == current_user.id,
        ),
    )
    db.execute(
        delete(SubjectAssessment).where(
            SubjectAssessment.subject_id.in_(subject_ids),
        ),
    )
    db.execute(delete(Subject).where(Subject.user_id == current_user.id))
    db.execute(delete(Semester).where(Semester.user_id == current_user.id))
    db.execute(delete(UserAvatar).where(UserAvatar.user_id == current_user.id))
    db.execute(delete(Deadline).where(Deadline.owner_id == current_user.id))
    db.execute(
        delete(EmailVerification).where(
            EmailVerification.user_id == current_user.id,
        ),
    )
    db.delete(current_user)
    db.commit()
    invalidate_user_cache(
        current_user.id, "subjects", "performance", "deadlines", "library"
    )
    failed_files = remove_stored_files(storage_keys)
    if failed_files:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                "The account was deleted, but some stored library files "
                "could not be removed."
            ),
        )
    return log_out()


def _start_session(user: User) -> JSONResponse:
    """The signed-in student's profile, with the login token set as a cookie.

    The token never appears in the body, so no page script can read it."""
    response = JSONResponse(UserResponse.model_validate(user).model_dump(mode="json"))
    response.headers.append("set-cookie", session_cookie(create_access_token(user.id)))
    return response


def _issue_verification_code(
    db: Session,
    user: User,
    verification: EmailVerification | None = None,
    *,
    allow_cooldown: bool = False,
) -> bool:
    now = datetime.now(timezone.utc)

    if verification is not None:
        elapsed = now - _as_utc(verification.sent_at)
        if elapsed < VERIFICATION_RESEND_COOLDOWN:
            if allow_cooldown:
                return False

            seconds_remaining = math.ceil(
                (VERIFICATION_RESEND_COOLDOWN - elapsed).total_seconds(),
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Wait {seconds_remaining} seconds before requesting another code.",
            )

    code = f"{secrets.randbelow(1_000_000):06d}"
    if verification is None:
        verification = EmailVerification(user_id=user.id)

    verification.code_hash = _hash_verification_code(code)
    verification.expires_at = now + VERIFICATION_CODE_TTL
    verification.sent_at = now
    verification.attempts = 0
    db.add(verification)
    db.commit()

    send_verification_code(user.email, code)
    return True


def _hash_verification_code(code: str) -> str:
    return hmac.new(
        settings.secret_key.encode("utf-8"),
        code.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)
