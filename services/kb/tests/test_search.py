"""Hybrid search (M6) and the HTTP API on real Postgres, with stand-in models."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from ideagate_common.schemas import Source
from kb_service.cards import card_id
from kb_service.ingest import Ingester
from kb_service.main import app, get_searcher, get_store
from kb_service.search import Searcher
from kb_service.store import Filters, KbStore

from .conftest import add_raw, item

ITEMS = [
    item(
        Source.HN,
        "1",
        "Show HN: FlashLearn – flashcards from lecture notes",
        "Students upload lecture notes and get spaced repetition flashcards for exams",
        published=datetime(2026, 11, 20, tzinfo=UTC),
    ),
    item(
        Source.GITHUB,
        "o/ledger",
        "o/ledger",
        "Open source invoice and accounting tool for small business payments",
        tags=["fintech"],
        published=datetime(2025, 6, 1, tzinfo=UTC),
    ),
    item(
        Source.YC,
        "medi",
        "Medi",
        "Scheduling software for clinics and patients",
        tags=["Healthcare", "Winter 2024"],
        published=datetime(2026, 1, 5, tzinfo=UTC),
    ),
    item(
        Source.HN,
        "4",
        "Ask HN: How do you study for exams?",
        "I keep forgetting what I learn; what tools help students revise",
        published=datetime(2026, 10, 1, tzinfo=UTC),
    ),
    # same page as item 1: a duplicate, never returned
    item(
        Source.HN,
        "5",
        "FlashLearn launch",
        "flashcards lecture notes exams students",
        url="https://example.org/hn/1",
    ),
]


@pytest.fixture
def loaded(engine: Engine, ingester: Ingester) -> None:
    add_raw(engine, ITEMS)
    assert ingester.run().ok


def ids(hits: list) -> list[str]:  # type: ignore[type-arg]
    return [h.evidence.card_id for h in hits]


@pytest.mark.usefixtures("loaded")
def test_search_finds_relevant_cards_as_citable_evidence(searcher: Searcher) -> None:
    hits = searcher.search("flashcards for students revising exams", limit=3)
    assert hits[0].evidence.card_id == card_id("hn", "1")
    assert hits[0].evidence.evidence_id == f"{card_id('hn', '1')}#c1"
    assert hits[0].evidence.url == "https://example.org/hn/1"
    assert card_id("hn", "5") not in ids(hits)  # duplicate hidden
    assert len(set(ids(hits))) == len(hits)


@pytest.mark.usefixtures("loaded")
def test_keyword_search_finds_exact_words(store: KbStore) -> None:
    found = store.text_candidates("invoice accounting", Filters(), 10)
    assert [c.card_id for c in found] == [card_id("github", "o/ledger")]
    assert store.text_candidates("the of and", Filters(), 10) == []  # only stop words


@pytest.mark.usefixtures("loaded")
def test_filters_by_source_niche_and_date(searcher: Searcher) -> None:
    query = "students exams flashcards clinics payments"
    only_yc = searcher.search(query, filters=Filters(sources=("yc",)))
    assert ids(only_yc) == [card_id("yc", "medi")]
    health = searcher.search(query, filters=Filters(niches=("health",)))
    assert ids(health) == [card_id("yc", "medi")]
    recent = searcher.search(query, filters=Filters(published_after=date(2026, 10, 1)))
    assert set(ids(recent)) == {card_id("hn", "1"), card_id("hn", "4")}
    old = searcher.search(query, filters=Filters(published_before=date(2025, 12, 31)))
    assert ids(old) == [card_id("github", "o/ledger")]


@pytest.mark.usefixtures("loaded")
def test_rerank_orders_by_the_reranker(searcher: Searcher) -> None:
    plain = searcher.search("study exams tools", rerank=False)
    reranked = searcher.search("study exams tools", rerank=True)
    assert set(ids(plain)) == set(ids(reranked))
    scores = [h.score for h in reranked]
    assert scores == sorted(scores, reverse=True)


@pytest.fixture
def client(store: KbStore, searcher: Searcher) -> Iterator[TestClient]:
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_searcher] = lambda: searcher
    yield TestClient(app)  # no `with`: the lifespan (real models) is not started
    app.dependency_overrides.clear()


@pytest.mark.usefixtures("loaded")
def test_api_search_card_stats_and_ready(client: TestClient) -> None:
    response = client.post(
        "/search", json={"query": "clinic scheduling", "limit": 2, "sources": ["yc"]}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 1 and body["hits"][0]["name"] == "Medi"
    assert body["hits"][0]["evidence"]["evidence_id"].endswith("#c1")

    card = client.get(f"/cards/{card_id('yc', 'medi')}").json()
    assert card["source"] == "yc" and card["chunks"][0]["chunk_no"] == 1
    assert client.get("/cards/card_doesnotexist").status_code == 404
    assert client.get("/cards/not-a-card").status_code == 404

    assert client.get("/stats").json()["cards"] == 4
    assert client.get("/ready").json() == {"status": "ready"}
    metrics = client.get("/metrics").text
    assert 'ideagate_kb_cards{source="hn"} 2.0' in metrics


def test_api_rejects_bad_input(client: TestClient) -> None:
    assert client.post("/search", json={"query": "x"}).status_code == 422
    assert client.post("/search", json={"query": "ok query", "limit": 500}).status_code == 422
    assert client.post("/search", json={"query": "ok", "extra": 1}).status_code == 422
