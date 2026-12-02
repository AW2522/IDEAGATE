from datetime import date

import pytest
from pydantic import ValidationError

from ideagate_common.schemas import DimensionScore, IdeaCard, StudentProfile


def _score(**overrides: object) -> DimensionScore:
    data: dict[str, object] = {
        "dimension": "demand_pain",
        "score": 3.5,
        "confidence": 0.7,
        "evidence_ids": ["card_8f21#c2"],
        "rubric_version": "demand_pain@v1",
        "model": "hosted",
    }
    data.update(overrides)
    return DimensionScore.model_validate(data)


def test_score_with_evidence_is_valid() -> None:
    assert _score().score == 3.5


def test_score_without_evidence_is_rejected() -> None:
    with pytest.raises(ValidationError, match="evidence ids"):
        _score(evidence_ids=[])


def test_abstained_score_may_have_no_evidence() -> None:
    assert _score(evidence_ids=[], abstained=True, score=0, confidence=0).abstained


@pytest.mark.parametrize("bad", [{"score": 5.5}, {"confidence": 1.2}, {"dimension": "vibes"}])
def test_score_out_of_range_is_rejected(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _score(**bad)


def test_unknown_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        _score(verdict="GO")  # scorers must never output a verdict


def test_profile_total_hours() -> None:
    profile = StudentProfile(
        user_id="u_1", hours_per_week=10, weeks_available=12, team_size=2, goal="portfolio"
    )
    assert profile.total_hours == 240


def test_card_id_format_enforced() -> None:
    with pytest.raises(ValidationError):
        IdeaCard(
            id="not-a-card",
            name="X",
            summary="",
            source="hackernews",
            url="https://example.com",
            fetched_at=date(2026, 11, 10),
            text="",
        )
