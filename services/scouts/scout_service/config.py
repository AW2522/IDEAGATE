"""Scout plans from config/scouts.yaml: which queries each source's scheduled run sends."""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import Field

from ideagate_common.schemas import Source, Strict


class ScoutQuery(Strict):
    query: str = Field(default="", max_length=200)
    limit: int = Field(default=50, ge=1, le=10000)
    days: int | None = Field(default=None, ge=1, le=3650)


class ScoutsConfig(Strict):
    version: str = Field(min_length=1)
    sources: dict[Source, list[ScoutQuery]]


def config_path() -> Path:
    """SCOUTS_CONFIG in a container (mounted ConfigMap); the repository file locally.
    The repository path is only worked out when needed: it does not exist in images."""
    env = os.environ.get("SCOUTS_CONFIG")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3] / "config" / "scouts.yaml"


def load_config(path: Path | None = None) -> ScoutsConfig:
    raw = yaml.safe_load((path or config_path()).read_text(encoding="utf-8"))
    return ScoutsConfig.model_validate(raw)
