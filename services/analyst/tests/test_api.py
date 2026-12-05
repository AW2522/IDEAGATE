"""The analyst's HTTP API on a real analysis (Postgres) with a stand-in for M6 search."""

from __future__ import annotations

from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from analyst_service.analyze import Analyst
from analyst_service.main import app, get_search, get_store
from analyst_service.store import AnalystStore
from ideagate_common.schemas import Niche, NicheDetail, NicheGap

from .conftest import seed_cards
from .test_analyze import TODAY, small_config


@pytest.fixture
def ids(engine: Engine, store: AnalystStore) -> dict[str, list[str]]:
    ids = seed_cards(engine)
    Analyst(store, small_config()).run(today=TODAY)
    return ids


@pytest.fixture
def client(store: AnalystStore, ids: dict[str, list[str]]) -> Iterator[TestClient]:
    async def search(query: str, limit: int) -> list[str]:
        # Two tutoring hits, one invoices hit, one unknown card.
        return [ids["tutoring"][0], ids["invoices"][0], ids["tutoring"][1], "card_unknown"]

    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_search] = lambda: search
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_niches_and_detail(client: TestClient) -> None:
    niches = [Niche.model_validate(n) for n in client.get("/niches").json()]
    assert len(niches) == 3
    detail = NicheDetail.model_validate(client.get(f"/niches/{niches[0].id}").json())
    assert detail.months and detail.example_cards
    rising = client.get("/niches", params={"trend": "rising"}).json()
    assert all(n["trend"] == "rising" for n in rising)
    assert client.get("/niches", params={"trend": "bogus"}).status_code == 422


def test_unknown_or_malformed_niche_is_404(client: TestClient) -> None:
    assert client.get("/niches/niche_00000000").status_code == 404
    assert client.get("/niches/../../etc").status_code == 404


def test_gaps_validate_against_the_schema(client: TestClient) -> None:
    body = client.get("/gaps", params={"limit": 5}).json()
    gaps = [NicheGap.model_validate(g) for g in body]
    assert gaps and gaps[0].rank == 1 and gaps[0].evidence_ids
    assert client.get("/gaps", params={"limit": 0}).status_code == 422


def test_match_votes_by_the_niches_of_the_search_hits(
    client: TestClient, store: AnalystStore, ids: dict[str, list[str]]
) -> None:
    body = client.post("/niches/match", json={"text": "help students revise", "limit": 3}).json()
    tutoring = store.niches_of_cards(ids["tutoring"][:1])[ids["tutoring"][0]]
    assert body[0]["niche"]["id"] == tutoring
    assert body[0]["weight"] == pytest.approx(2 / 3, abs=1e-3)
    assert len(body) == 2


def test_match_without_kb_or_when_kb_fails(client: TestClient) -> None:
    app.dependency_overrides[get_search] = lambda: None
    assert client.post("/niches/match", json={"text": "anything"}).status_code == 503

    async def broken(query: str, limit: int) -> list[str]:
        raise httpx.ConnectError("down")

    app.dependency_overrides[get_search] = lambda: broken
    assert client.post("/niches/match", json={"text": "anything"}).status_code == 502
    assert client.post("/niches/match", json={"text": "x"}).status_code == 422


def test_health_ready_stats_metrics(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
    stats = client.get("/stats").json()
    assert stats["niches"] == 3 and sum(stats["by_trend"].values()) == 3
    assert stats["last_run"]["status"] == "ok"
    metrics = client.get("/metrics").text
    assert "ideagate_analyst_niches" in metrics and "ideagate_analyst_gaps" in metrics
