"""Analysis settings from config/analyst.yaml (the `analyst-config` ConfigMap on k8s)."""

from __future__ import annotations

import os
from pathlib import Path

import yaml
from pydantic import Field, model_validator

from ideagate_common.schemas import Strict


class Clustering(Strict):
    k_min: int = Field(ge=2)
    k_max: int = Field(ge=2)
    k_step: int = Field(ge=1)
    restarts: int = Field(ge=1, le=20)
    max_iter: int = Field(ge=1, le=1000)
    seed: int
    silhouette_sample: int = Field(ge=50)

    @model_validator(mode="after")
    def range_is_valid(self) -> Clustering:
        if self.k_max < self.k_min:
            raise ValueError("k_max must be at least k_min")
        return self


class StableIds(Strict):
    min_similarity: float = Field(gt=0, le=1)


class Naming(Strict):
    words: int = Field(ge=1, le=6)
    keywords: int = Field(ge=1, le=30)
    min_cards: int = Field(ge=1)


class Trends(Strict):
    history_months: int = Field(ge=3, le=120)
    window_months: int = Field(ge=3, le=24)
    min_source_month: int = Field(ge=1)
    rising_slope: float = Field(gt=0)
    saturated_percentile: float = Field(gt=0, lt=1)


class Gaps(Strict):
    supply_months: int = Field(ge=1, le=120)
    min_signal_cards: int = Field(ge=1)
    min_score: float
    max_gaps: int = Field(ge=1, le=100)
    evidence: int = Field(ge=1, le=20)


class AnalystConfig(Strict):
    version: str = Field(min_length=1, max_length=32)
    clustering: Clustering
    stable_ids: StableIds
    naming: Naming
    trends: Trends
    gaps: Gaps


def config_path() -> Path:
    """ANALYST_CONFIG in a container (mounted ConfigMap); the repository file locally."""
    env = os.environ.get("ANALYST_CONFIG")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[3] / "config" / "analyst.yaml"


def load_config(path: Path | None = None) -> AnalystConfig:
    raw = yaml.safe_load((path or config_path()).read_text(encoding="utf-8"))
    return AnalystConfig.model_validate(raw)
