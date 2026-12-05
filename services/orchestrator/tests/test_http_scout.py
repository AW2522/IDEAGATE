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
    assert out.pages == 1
    assert out.model is None


def test_retriever_errors_raise_so_the_runner_retries() -> None:
    client = httpx.AsyncClient(
        base_url="http://kb",
        transport=httpx.MockTransport(lambda _: httpx.Response(503, json={"detail": "x"})),
    )
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(HttpRetriever(client).run(_validate_context("idea")))


def test_http_scorer_and_estimator_call_m9() -> None:
    from datetime import UTC, datetime

    from ideagate_common.schemas import Dimension, EvidenceItem
    from orchestrator_service.agents import HttpEstimator, HttpScorer

    def m9(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path == "/estimate":
            return httpx.Response(200, json={"hours": 150, "reason": "r", "tokens_in": 9,
                                             "tokens_out": 3, "cost_usd": 0.0001})  # fmt: skip
        assert request.url.path == "/score"
        assert body["dimension"] == "risk"
        assert body["evidence"][0]["evidence_id"] == "card_a#c0"
        score = {"dimension": "risk", "score": 4.2, "confidence": 0.8, "model": "m",
                 "evidence_ids": ["card_a#c0"], "rubric_version": "risk@v1"}  # fmt: skip
        out = {"score": score, "rubrics_version": "r1", "tokens_in": 700,
               "tokens_out": 100, "cost_usd": 0.0002, "attempts": 1}  # fmt: skip
        return httpx.Response(200, json=out)

    client = httpx.AsyncClient(base_url="http://m9", transport=httpx.MockTransport(m9))
    evidence = EvidenceItem(evidence_id="card_a#c0", card_id="card_a", quote="q", source="hn",
                            url="https://a.example", retrieved_at=datetime.now(UTC))  # fmt: skip
    ctx = ValidateContext(profile=_context().profile, idea_text="An idea", evidence=[evidence])
    out = asyncio.run(HttpScorer(Dimension.RISK, client).run(ctx))
    assert out.value.score == 4.2
    assert out.tokens_in == 700
    assert out.cost_usd == 0.0002
    hours = asyncio.run(HttpEstimator(client).run(ctx))
    assert hours.value == 150
    assert hours.tokens_out == 3


def test_http_scorer_error_raises_for_the_runner() -> None:
    from ideagate_common.schemas import Dimension
    from orchestrator_service.agents import HttpScorer

    client = httpx.AsyncClient(
        base_url="http://m9", transport=httpx.MockTransport(lambda r: httpx.Response(503))
    )
    ctx = ValidateContext(profile=_context().profile, idea_text="An idea")
    call = HttpScorer(Dimension.RISK, client).run(ctx)
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(call)


def test_http_critic_accepts_only_supported_challenges_and_guard_screens() -> None:
    from ideagate_common.schemas import Dimension, Objection
    from orchestrator_service.agents import HttpCritic, HttpGuard

    def m12(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path == "/screen":
            return httpx.Response(200, json={"allowed": True, "text": body["text"].upper()})
        supported = body["claims"][0]["evidence_ids"] == ["card_a#c0"]
        result = {"claim": "c", "supported": supported, "reason": "r", "method": "model"}
        return httpx.Response(200, json={"results": [result], "tokens_in": 50})

    client = httpx.AsyncClient(base_url="http://m12", transport=httpx.MockTransport(m12))
    profile = _context().profile
    none = asyncio.run(HttpCritic(client).run(ValidateContext(profile=profile, idea_text="x")))
    assert none.value == []
    assert none.tokens_in == 0  # no challenge: no call
    good = Objection(dimension=Dimension.RISK, claim="A risk", evidence_ids=["card_a#c0"])
    bad = Objection(dimension=Dimension.RISK, claim="A risk", evidence_ids=["card_b#c0"])
    for objection, accepted in ((good, [good]), (bad, [])):
        ctx = ValidateContext(profile=profile, idea_text="x", challenge=objection)
        assert asyncio.run(HttpCritic(client).run(ctx)).value == accepted
    rail = asyncio.run(HttpGuard(client).run(ValidateContext(profile=profile, idea_text="abc")))
    assert rail.value.allowed
    assert rail.value.text == "ABC"


def test_the_run_id_is_sent_for_the_tool_layer_budget() -> None:
    seen: list[str | None] = []

    def scouts(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("x-run-id"))
        return httpx.Response(200, json={"report": {}, "items": []})

    client = httpx.AsyncClient(base_url="http://scouts", transport=httpx.MockTransport(scouts))
    ctx = _context()
    ctx.run_id = "run_0123456789ab"
    asyncio.run(HttpScout("hn", client).run(ctx))
    asyncio.run(HttpScout("hn", client).run(_context()))
    assert seen == ["run_0123456789ab", None]
