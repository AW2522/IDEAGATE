"""Gateway settings from environment variables (ConfigMap and Secret on Kubernetes)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    profiles_url: str
    orchestrator_url: str
    traces_url: str
    redis_url: str
    jwt_secret: str
    rate_limit_per_minute: int
    auth_rate_limit_per_minute: int
    cors_origins: tuple[str, ...]
    upstream_timeout_seconds: float


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 16:
        raise RuntimeError("JWT_SECRET must be set to at least 16 characters")
    origins = os.environ.get("CORS_ORIGINS", "http://localhost:5173")
    return Settings(
        # Service names, never localhost: inside Kubernetes these resolve via DNS.
        profiles_url=os.environ.get("PROFILES_URL", "http://profiles:8000"),
        orchestrator_url=os.environ.get("ORCHESTRATOR_URL", "http://orchestrator:8000"),
        traces_url=os.environ.get("TRACES_URL", "http://traces:8000"),
        redis_url=os.environ.get("REDIS_URL", "redis://redis:6379/0"),
        jwt_secret=secret,
        rate_limit_per_minute=int(os.environ.get("RATE_LIMIT_PER_MINUTE", "120")),
        auth_rate_limit_per_minute=int(os.environ.get("AUTH_RATE_LIMIT_PER_MINUTE", "10")),
        cors_origins=tuple(o.strip() for o in origins.split(",") if o.strip()),
        upstream_timeout_seconds=float(os.environ.get("UPSTREAM_TIMEOUT_SECONDS", "10")),
    )
