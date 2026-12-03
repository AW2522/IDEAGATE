"""Scout settings from environment variables (`app-config` and `app-secrets` on k8s)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .config import config_path


@dataclass(frozen=True)
class Settings:
    database_url: str
    tools_url: str
    snapshot_dir: Path
    config_path: Path
    tools_timeout_seconds: float

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ.get
        database_url = env("DATABASE_URL", "")
        if not database_url:
            raise RuntimeError("DATABASE_URL must be set")
        return cls(
            database_url=database_url,
            tools_url=env("TOOLS_URL", "http://tools:8000"),
            snapshot_dir=Path(env("SNAPSHOT_DIR", "/data/snapshots")),
            config_path=config_path(),
            # A connector call can include rate-limit waits and an 11 MB download.
            tools_timeout_seconds=float(env("TOOLS_TIMEOUT_SECONDS", "300")),
        )
