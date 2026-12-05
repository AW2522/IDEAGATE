"""U5 through M3: the saved profile goes to M9's /clarify; without M9 nothing is asked."""

from __future__ import annotations

import httpx

from orchestrator_service.main import app as m3_app
from scorer_service.main import app as m9_app

from .conftest import World

VAGUE = "An assistant that recommends study groups; users sign up and share their notes."


def test_questions_use_the_saved_profile(world: World) -> None:
    m3_app.state.scorers = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=m9_app), base_url="http://m9"
    )
    r = world.m3.post("/clarify", json={"user_id": world.user_id, "text": VAGUE})
    assert r.status_code == 200, r.text
    # The profile has skills and a laptop (conftest), so all three questions apply.
    assert [q["id"] for q in r.json()["questions"]] == ["stack", "data", "own_model"]


def test_unknown_user_is_a_404(world: World) -> None:
    m3_app.state.scorers = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=m9_app), base_url="http://m9"
    )
    r = world.m3.post("/clarify", json={"user_id": "u_nobody", "text": VAGUE})
    assert r.status_code == 404


def test_without_m9_no_questions(world: World) -> None:
    m3_app.state.scorers = None
    r = world.m3.post("/clarify", json={"user_id": world.user_id, "text": VAGUE})
    assert r.json() == {"questions": []}
