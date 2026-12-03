"""Load and validate the verdict rules (config/verdict.yaml, a ConfigMap on Kubernetes)."""

from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ideagate_common.schemas import Dimension, Goal, Thresholds


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvidenceGateConfig(_Section):
    min_sources: int = Field(ge=1)
    min_platforms: int = Field(ge=1)


class DuplicateGateConfig(_Section):
    min_differentiation_to_pass: float = Field(ge=0, le=5)


class ChallengeConfig(_Section):
    penalty_per_objection: float = Field(gt=0)
    max_penalty: float = Field(gt=0)
    confidence_penalty: float = Field(ge=0, le=1)


class SensitivityConfig(_Section):
    weight_shift: float = Field(gt=0, lt=1)
    score_shift: float = Field(gt=0, le=5)


class VerdictConfig(_Section):
    version: str
    thresholds: Thresholds
    min_confidence: float = Field(ge=0, le=1)
    evidence_gate: EvidenceGateConfig
    duplicate_gate: DuplicateGateConfig
    challenge: ChallengeConfig
    sensitivity: SensitivityConfig
    weights: dict[Goal, dict[Dimension, float]]

    @field_validator("weights")
    @classmethod
    def weights_cover_all_and_sum_to_100(
        cls, weights: dict[Goal, dict[Dimension, float]]
    ) -> dict[Goal, dict[Dimension, float]]:
        for goal in Goal:
            if goal not in weights:
                raise ValueError(f"missing weights for goal '{goal}'")
            row = weights[goal]
            if set(row) != set(Dimension):
                raise ValueError(f"weights for '{goal}' must list all six dimensions")
            if any(w < 0 for w in row.values()):
                raise ValueError(f"weights for '{goal}' must not be negative")
            if abs(sum(row.values()) - 100) > 1e-6:
                raise ValueError(f"weights for '{goal}' must sum to 100")
        return weights


def load_config(path: Path) -> VerdictConfig:
    with path.open(encoding="utf-8") as f:
        return VerdictConfig.model_validate(yaml.safe_load(f))
