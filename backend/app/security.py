from pwdlib import PasswordHash

from datetime import datetime, timedelta, timezone

import jwt

from app.config import settings

password_hasher = PasswordHash.recommended()

# The login token lives only in this HttpOnly cookie, so page scripts (and any
# script injected into a page) can never read it.
SESSION_COOKIE = "access_token"


def create_access_token(user_id: int) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(
        minutes=settings.access_token_expire_minutes,
    )
    return jwt.encode(
        {"sub": str(user_id), "exp": expires_at},
        settings.secret_key,
        algorithm="HS256",
    )


def session_cookie(token: str | None) -> str:
    """The Set-Cookie value that stores the login token, or clears it for None.

    Built by hand because Starlette only writes the Partitioned attribute on
    Python 3.14+. The frontend (GitHub Pages) and the API (Render) are
    different sites, so in production the cookie is SameSite=None, which
    browsers accept only with Secure. Partitioned (CHIPS) keeps it working in
    browsers that block unpartitioned third-party cookies.
    """
    max_age = settings.access_token_expire_minutes * 60 if token else 0
    parts = [f"{SESSION_COOKIE}={token or ''}", f"Max-Age={max_age}", "Path=/", "HttpOnly"]
    if settings.auth_cookie_secure:
        parts += ["Secure", "SameSite=None", "Partitioned"]
    else:
        parts.append("SameSite=Lax")
    return "; ".join(parts)


def hash_password(password: str) -> str:
    """Return a secure hash of a plain-text password."""
    return password_hasher.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    """Check a submitted password against its stored hash."""
    return password_hasher.verify(password, hashed_password)
