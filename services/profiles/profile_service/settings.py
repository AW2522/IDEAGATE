"""Settings come from environment variables (a ConfigMap and Secret on Kubernetes)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    jwt_secret: str
    jwt_ttl_minutes: int
    cache_ttl_seconds: int


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 16:
        raise RuntimeError("JWT_SECRET must be set to at least 16 characters")
    return Settings(
        database_url=os.environ.get(
            "DATABASE_URL", "postgresql+psycopg://ideagate:ideagate@localhost:5432/ideagate"
        ),
        redis_url=os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
        jwt_secret=secret,
        jwt_ttl_minutes=int(os.environ.get("JWT_TTL_MINUTES", "60")),
        cache_ttl_seconds=int(os.environ.get("CACHE_TTL_SECONDS", "86400")),
    )
