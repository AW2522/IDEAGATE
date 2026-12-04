"""Analyst settings from environment variables (`app-config`/`app-secrets` on k8s)."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database_url: str
    kb_url: str  # M6, used by POST /niches/match
    timeout_seconds: float

    @classmethod
    def from_env(cls) -> Settings:
        database_url = os.environ.get("DATABASE_URL", "")
        if not database_url:
            raise RuntimeError("DATABASE_URL must be set")
        return cls(
            database_url=database_url,
            kb_url=os.environ.get("KB_URL", "").rstrip("/"),
            timeout_seconds=float(os.environ.get("UPSTREAM_TIMEOUT_SECONDS", "10")),
        )
