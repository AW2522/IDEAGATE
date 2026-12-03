"""The real M4 scout agent, against a fake scouts service."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from ideagate_common.schemas import StudentProfile
from orchestrator_service.agents import DiscoverContext, HttpScout


def _context(**profile: object) -> DiscoverContext:
    base = {
        "user_id": "u_1",
        "skills": ["python"],
        "hours_per_week": 10,
        "weeks_available": 8,
        "team_size": 2,
        "goal": "portfolio",
    }
    return DiscoverContext(profile=StudentProfile.model_validate({**base, **profile}))


def test_items_become_trends_for_the_first_interest() -> None:
    sent: list[dict[str, object]] = []

    def scouts(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/scout/hn"
        sent.append(json.loads(request.content))
        items = [
            {"title": "Study planner", "summary": "Plan exams", "url": "https://a.example"},
            {"title": "Flashcards", "summary": "", "url": "https://b.example"},
        ]
        return httpx.Response(200, json={"report": {}, "items": items})

    client = httpx.AsyncClient(base_url="http://scouts", transport=httpx.MockTransport(scouts))
    out = asyncio.run(HttpScout("hn", client).run(_context(interests=["education", "music"])))
    assert sent == [{"query": "education", "limit": 10, "days": 365}]
    assert [(t.name, t.source, t.summary) for t in out.value] == [
        ("Study planner", "hn", "Plan exams"),
        ("Flashcards", "hn", "https://b.example"),  # no summary: the link instead
    ]
    assert out.model is None  # real data, not a stub label


def test_scout_errors_raise_so_the_runner_retries() -> None:
    client = httpx.AsyncClient(
        base_url="http://scouts",
        transport=httpx.MockTransport(lambda _: httpx.Response(502, json={"detail": "x"})),
    )
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(HttpScout("yc", client).run(_context()))
