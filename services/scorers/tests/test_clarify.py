"""U5: clarifying questions are asked only when the answer changes a computed feature."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from ideagate_common.schemas import ClarifyQuestion, Compute, EvidenceItem, StudentProfile
from scorer_service.clarify import questions
from scorer_service.features import NicheSignal, compute
from scorer_service.main import app

PROFILE = StudentProfile(
    user_id="u_1", skills=["python", "react"], hours_per_week=10, weeks_available=10,
    team_size=2, goal="portfolio",
)  # fmt: skip
VAGUE = "An assistant that recommends study groups; users sign up and share their notes."
CLEAR = (
    "A React and Python app for clinic patients to book visits; health records stay on the "
    "server and we fine-tune a model on a GPU for triage."
)
EVIDENCE = [
    EvidenceItem(
        evidence_id="card_a#c0", card_id="card_a", quote="students struggle to find groups",
        source="hn", url="https://example.org/a", retrieved_at=datetime(2026, 12, 1, tzinfo=UTC),
    )
]  # fmt: skip


def ids(asked: list[ClarifyQuestion]) -> list[str]:
    return [q.id for q in asked]


def test_a_vague_idea_gets_the_three_questions() -> None:
    assert ids(questions(VAGUE, PROFILE)) == ["stack", "data", "own_model"]


def test_an_idea_that_already_says_it_gets_none() -> None:
    assert questions(CLEAR, PROFILE) == []


def test_nothing_the_profile_holds_is_asked() -> None:
    no_skills = PROFILE.model_copy(update={"skills": []})
    with_gpu = PROFILE.model_copy(update={"compute": Compute.FREE_GPU})
    assert "stack" not in ids(questions(VAGUE, no_skills))
    assert "own_model" not in ids(questions(VAGUE, with_gpu))


def test_no_user_data_no_data_question() -> None:
    assert "data" not in ids(questions("A command line tool that formats Python code.", PROFILE))


def answers(question: ClarifyQuestion) -> list[str]:
    if not question.choices:
        return [question.prefix + "python and react."]
    return [c.adds for c in question.choices if c.adds]


@pytest.mark.parametrize("question", questions(VAGUE, PROFILE), ids=lambda q: q.id)
def test_every_answer_changes_a_feature_of_the_dimensions_it_names(
    question: ClarifyQuestion,
) -> None:
    for answer in answers(question):
        answered = f"{VAGUE}\n{answer}"
        changed = [
            d
            for d in question.changes
            if compute(d, VAGUE, PROFILE, EVIDENCE, NicheSignal())
            != compute(d, answered, PROFILE, EVIDENCE, NicheSignal())
        ]
        assert changed, f"{question.id}: {answer!r} changes nothing"


def test_the_endpoint() -> None:
    client = TestClient(app)
    body = {"idea_text": VAGUE, "profile": PROFILE.model_dump(mode="json")}
    out = client.post("/clarify", json=body)
    assert out.status_code == 200
    assert [q["id"] for q in out.json()["questions"]] == ["stack", "data", "own_model"]
    assert client.post("/clarify", json={"idea_text": "x"}).status_code == 422
