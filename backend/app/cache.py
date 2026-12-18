import json
import logging
from typing import Any

from redis import Redis
from redis.backoff import ExponentialBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from app.config import settings

logger = logging.getLogger(__name__)

# Tuned for a read-heavy app on a remote, TLS-only Redis (Upstash):
# - a connect timeout long enough for a TLS handshake, but reads that give up
#   quickly so a slow cache never slows a request more than the database would;
# - one quick retry, because Upstash closes idle connections and the first
#   command on such a connection fails even though Redis is healthy;
# - a health check before reusing a connection idle for 30 seconds, which
#   catches most of those closed connections before a command is sent.
redis_client: Redis = Redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=2,
    socket_timeout=1,
    socket_keepalive=True,
    health_check_interval=30,
    retry=Retry(ExponentialBackoff(cap=0.2, base=0.02), retries=1),
    max_connections=20,
)


def user_cache_key(resource: str, user_id: int) -> str:
    return f"{resource}:v1:{user_id}"


def get_cached_json(key: str) -> Any | None:
    try:
        cached_value = redis_client.get(key)
    except RedisError:
        logger.warning("Redis cache read failed for key %s.", key, exc_info=True)
        return None

    if cached_value is None:
        return None

    try:
        return json.loads(cached_value)
    except json.JSONDecodeError:
        logger.warning("Redis cache entry for key %s is invalid JSON.", key)
        return None


def set_cached_json(key: str, value: Any) -> None:
    try:
        redis_client.set(
            key,
            json.dumps(value, separators=(",", ":")),
            ex=settings.cache_ttl_seconds,
        )
    except RedisError:
        logger.warning("Redis cache write failed for key %s.", key, exc_info=True)


def invalidate_user_cache(user_id: int, *resources: str) -> None:
    keys = [user_cache_key(resource, user_id) for resource in resources]

    if not keys:
        return

    try:
        redis_client.delete(*keys)
    except RedisError:
        logger.warning("Redis cache invalidation failed.", exc_info=True)