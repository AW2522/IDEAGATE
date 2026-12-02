from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from ideagate_common.schemas import VerdictRequest
from verdict_engine.config import VerdictConfig, load_config

REPO_ROOT = Path(__file__).resolve().parents[3]

# Worked example from Project Description 5.4 (portfolio goal).
WORKED_EXAMPLE = {
    "demand_pain": 3.5,
    "competition": 2.0,
    "differentiation": 3.0,
    "feasibility": 4.0,
    "risk": 3.5,
    "learning": 4.5,
}


@pytest.fixture(scope="session")
def config() -> VerdictConfig:
    return load_config(REPO_ROOT / "config" / "verdict.yaml")


MakeRequest = Callable[..., VerdictRequest]


@pytest.fixture
def make_request() -> MakeRequest:
    """Build a valid request; tests override only what they are about."""

    def build(
        values: dict[str, float] | None = None,
        confidences: dict[str, float] | None = None,
        abstained: tuple[str, ...] = (),
        goal: str = "portfolio",
        hours_per_week: float = 10,
        weeks: int = 12,
        team_size: int = 2,
        **overrides: Any,
    ) -> VerdictRequest:
        values = values or WORKED_EXAMPLE
        confidences = confidences or {}
        scores = [
            {
                "dimension": dim,
                "score": 0 if dim in abstained else value,
                "confidence": 0 if dim in abstained else confidences.get(dim, 0.8),
                "evidence_ids": [] if dim in abstained else [f"card_{dim[:4]}#c0"],
                "abstained": dim in abstained,
                "rubric_version": f"{dim}@v1",
                "model": "test",
            }
            for dim, value in values.items()
        ]
        data: dict[str, Any] = {
            "idea_id": "idea_1",
            "run_id": "run_1",
            "profile": {
                "user_id": "u_1",
                "hours_per_week": hours_per_week,
                "weeks_available": weeks,
                "team_size": team_size,
                "goal": goal,
            },
            "scores": scores,
            "n_sources": 5,
            "n_platforms": 3,
            "estimated_hours": 100,
        }
        data.update(overrides)
        return VerdictRequest.model_validate(data)

    return build


def uniform(value: float, **overrides: float) -> dict[str, float]:
    """All six dimensions at one value. Uniform scores give a weighted score of 20 x value."""
    values = dict.fromkeys(WORKED_EXAMPLE, value)
    values.update(overrides)
    return values
