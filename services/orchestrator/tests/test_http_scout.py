"""The real M4 scout agent, against a fake scouts service."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from ideagate_common.schemas import StudentProfile
from orchestrator_service.agents import (
    DiscoverContext,
    HttpRetriever,
    HttpScout,
    ValidateContext,
)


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


def _validate_context(idea: str) -> ValidateContext:
    return ValidateContext(profile=_context().profile, idea_text=idea)


def test_retriever_returns_kb_hits_as_evidence() -> None:
    sent: list[dict[str, object]] = []
    evidence = {
        "evidence_id": "card_abc#c2",
        "card_id": "card_abc",
        "quote": "Flashcards from lecture notes",
        "source": "hn",
        "url": "https://news.ycombinator.com/item?id=1",
        "retrieved_at": "2026-12-03T10:00:00Z",
    }

    def kb(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/search"
        sent.append(json.loads(request.content))
        hit = {"evidence": evidence, "name": "x", "score": 1.0, "fused": 0.1, "niche_tags": []}
        return httpx.Response(200, json={"query": "q", "count": 1, "hits": [hit]})

    client = httpx.AsyncClient(base_url="http://kb", transport=httpx.MockTransport(kb))
    out = asyncio.run(HttpRetriever(client).run(_validate_context("  An app\n for flashcards  ")))
    assert sent == [{"query": "An app for flashcards", "limit": 10}]
    assert [e.evidence_id for e in out.value] == ["card_abc#c2"]
    assert out.pages == 1 and out.model is None


def test_retriever_errors_raise_so_the_runner_retries() -> None:
    client = httpx.AsyncClient(
        base_url="http://kb",
        transport=httpx.MockTransport(lambda _: httpx.Response(503, json={"detail": "x"})),
    )
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(HttpRetriever(client).run(_validate_context("idea")))
