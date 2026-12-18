"""Fixed-window rate limiting backed by Redis (Upstash in production)."""

import hashlib
import logging
from collections.abc import Callable

from fastapi import Depends, HTTPException, Request, status
from redis.exceptions import RedisError

from app import cache
from app.config import settings
from app.dependencies import get_current_user
from app.models import User

logger = logging.getLogger(__name__)

MINUTE = 60
HOUR = 60 * MINUTE
DAY = 24 * HOUR


def _rate_limit_key(scope: str, identifier: str) -> str:
    # Hash identifiers so emails and IPs are not stored in Redis in plain text.
    digest = hashlib.sha256(identifier.encode("utf-8")).hexdigest()[:32]
    return f"ratelimit:v1:{scope}:{digest}"


def enforce_rate_limit(
    scope: str,
    identifier: str,
    limit: int,
    window_seconds: int,
) -> None:
    """Allow `limit` calls per `window_seconds` for one identifier, else 429.

    If Redis is unreachable the request is allowed (fail open), so a Redis
    outage degrades protection instead of taking the whole API down.
    """
    if not settings.rate_limit_enabled:
        return

    key = _rate_limit_key(scope, identifier)
    try:
        pipeline = cache.redis_client.pipeline(transaction=False)
        # SET NX EX starts the window with its expiry; INCR keeps that expiry.
        pipeline.set(key, 0, ex=window_seconds, nx=True)
        pipeline.incr(key)
        _, count = pipeline.execute()
        if count <= limit:
            return
        retry_after = cache.redis_client.ttl(key)
    except RedisError:
        logger.warning("Rate limit check failed; allowing request.", exc_info=True)
        return

    if not isinstance(retry_after, int) or retry_after < 1:
        retry_after = window_seconds
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many requests. Please wait a moment and try again.",
        headers={"Retry-After": str(retry_after)},
    )


def client_ip(request: Request) -> str:
    forwarded_for = request.headers.get("x-forwarded-for", "")
    entries = [entry.strip() for entry in forwarded_for.split(",") if entry.strip()]
    proxies = settings.trusted_proxy_count
    if proxies and len(entries) >= proxies:
        return entries[-proxies]
    return request.client.host if request.client else "unknown"


def limit_by_ip(scope: str, limit: int, window_seconds: int) -> Callable:
    def dependency(request: Request) -> None:
        enforce_rate_limit(f"{scope}:ip", client_ip(request), limit, window_seconds)

    return dependency


def limit_by_user(scope: str, limit: int, window_seconds: int) -> Callable:
    # get_current_user is cached per request by FastAPI, so this adds no query.
    def dependency(current_user: User = Depends(get_current_user)) -> None:
        enforce_rate_limit(
            f"{scope}:user",
            str(current_user.id),
            limit,
            window_seconds,
        )

    return dependency
