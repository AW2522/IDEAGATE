"""Knowledge base settings from environment variables (`app-config`/`app-secrets` on k8s)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    models_dir: Path
    threads: int  # CPU threads per model; the node is shared with every other pod

    @classmethod
    def from_env(cls) -> Settings:
        database_url = os.environ.get("DATABASE_URL", "")
        if not database_url:
            raise RuntimeError("DATABASE_URL must be set")
        return cls(
            database_url=database_url,
            models_dir=Path(os.environ.get("MODELS_DIR", "/models")),
            threads=int(os.environ.get("MODEL_THREADS", "2")),
        )
