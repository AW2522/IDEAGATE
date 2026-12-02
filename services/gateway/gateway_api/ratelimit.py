"""Fixed-window rate limits stored in Redis, so all gateway replicas share one count.

If Redis is unreachable the request is allowed (fail open) and the event is counted:
a cache outage should not take the whole product down.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, cast

from fastapi import Depends, HTTPException, Request, status
from prometheus_client import Counter
from redis import Redis
from redis.exceptions import RedisError

from .settings import get_settings

RATE_LIMITED = Counter("ideagate_gateway_rate_limited_total", "Requests rejected (429)", ["scope"])
RATE_LIMIT_ERRORS = Counter(
    "ideagate_gateway_rate_limit_errors_total", "Rate-limit checks skipped (Redis down)"
)


@lru_cache(maxsize=1)
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, socket_timeout=1)


def client_identity(request: Request) -> str:
    """The user's token if present (one budget per login), else the client address."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return "t:" + auth[7:][-24:]  # tail of the token is unique enough as a key
    return "ip:" + (request.client.host if request.client else "unknown")


def check_limit(redis: Redis, key: str, limit: int, window_seconds: int = 60) -> int | None:
    """Count one request. Return seconds to wait if over the limit, else None."""
    window = int(time.time() // window_seconds)
    full_key = f"rl:{key}:{window}"
    count = cast(int, redis.incr(full_key))
    if count == 1:
        redis.expire(full_key, window_seconds)
    if count > limit:
        return window_seconds - int(time.time() % window_seconds)
    return None


def rate_limit(scope: str, limit_of: Callable[[], int]) -> Callable[..., None]:
    """Build a FastAPI dependency limiting one scope (e.g. 'auth', 'api')."""

    def dependency(request: Request, redis: Annotated[Redis, Depends(get_redis)]) -> None:
        try:
            retry_after = check_limit(redis, f"{scope}:{client_identity(request)}", limit_of())
        except RedisError:
            RATE_LIMIT_ERRORS.inc()
            return
        if retry_after is not None:
            RATE_LIMITED.labels(scope=scope).inc()
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "too many requests, slow down",
                headers={"Retry-After": str(retry_after)},
            )

    return dependency


auth_limit = rate_limit("auth", lambda: get_settings().auth_rate_limit_per_minute)
api_limit = rate_limit("api", lambda: get_settings().rate_limit_per_minute)
