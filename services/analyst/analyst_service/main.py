"""HTTP API of the niche and trend analyst (M7, internal). It only reads what the last
analysis run wrote (the CronJob `analyst` computes it after each ingestion).

GET  /niches             named niches with trend (rising | flat | saturated)
GET  /niches/{id}        one niche with its monthly series and example cards
GET  /gaps               ranked gaps with evidence ids (for M8 and M9)
POST /niches/match       niches that fit an idea text (Discover step 2, M9 trend feature)
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, generate_latest
from pydantic import Field
from sqlalchemy import create_engine

from ideagate_common.schemas import (
    NICHE_ID,
    Niche,
    NicheDetail,
    NicheGap,
    NicheMatch,
    Strict,
    Trend,
)

from .settings import Settings
from .store import AnalystStore

NICHES = Gauge("ideagate_analyst_niches", "Active niches", ["trend"])
GAPS = Gauge("ideagate_analyst_gaps", "Gaps found by the last analysis run")
LAST_RUN_AGE = Gauge(
    "ideagate_analyst_last_run_age_hours", "Hours since the last successful analysis started"
)

# text, limit -> card ids of the best search hits, best first
CardSearch = Callable[[str, int], Awaitable[list[str]]]


def kb_search(client: httpx.AsyncClient, kb_url: str) -> CardSearch:
    async def search(query: str, limit: int) -> list[str]:
        response = await client.post(
            f"{kb_url}/search", json={"query": query, "limit": limit, "rerank": False}
        )
        response.raise_for_status()
        return [hit["evidence"]["card_id"] for hit in response.json()["hits"]]

    return search


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings.from_env()
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    client = httpx.AsyncClient(timeout=settings.timeout_seconds)
    app.state.store = AnalystStore(engine)
    app.state.search = kb_search(client, settings.kb_url) if settings.kb_url else None
    try:
        yield
    finally:
        await client.aclose()
        engine.dispose()


app = FastAPI(title="IdeaGate M7 Niche and Trend Analyst", version="0.1.0", lifespan=lifespan)


def get_store(request: Request) -> AnalystStore:
    store: AnalystStore = request.app.state.store
    return store


def get_search(request: Request) -> CardSearch | None:
    search: CardSearch | None = request.app.state.search
    return search


StoreDep = Annotated[AnalystStore, Depends(get_store)]


@app.get("/niches")
def list_niches(store: StoreDep, trend: Trend | None = None) -> list[Niche]:
    return [Niche.model_validate(n) for n in store.list_niches(trend.value if trend else None)]


@app.get("/niches/{niche_id}")
def niche(niche_id: str, store: StoreDep) -> NicheDetail:
    if not re.fullmatch(NICHE_ID, niche_id):
        raise HTTPException(404, "niche not found")
    found = store.niche(niche_id)
    if found is None:
        raise HTTPException(404, "niche not found")
    return NicheDetail.model_validate(found)


@app.get("/gaps")
def gaps(store: StoreDep, limit: Annotated[int, Query(ge=1, le=100)] = 10) -> list[NicheGap]:
    return [NicheGap.model_validate(g) for g in store.gaps(limit)]


class MatchIn(Strict):
    text: str = Field(min_length=2, max_length=500)
    limit: int = Field(default=3, ge=1, le=10)


MATCH_HITS = 30  # search hits that vote for niches


@app.post("/niches/match")
async def match(
    body: MatchIn,
    store: StoreDep,
    search: Annotated[CardSearch | None, Depends(get_search)],
) -> list[NicheMatch]:
    """The niches of the cards most similar to the text; weight = share of those cards."""
    if search is None:
        raise HTTPException(503, "KB_URL is not configured")
    try:
        card_ids = await search(" ".join(body.text.split()), MATCH_HITS)
    except httpx.HTTPError as exc:
        raise HTTPException(502, f"knowledge base: {type(exc).__name__}") from exc
    niche_of = store.niches_of_cards(card_ids)
    votes = Counter(niche_of[c] for c in card_ids if c in niche_of)
    total = sum(votes.values())
    if not total:
        return []
    by_id = {n["id"]: n for n in store.list_niches()}
    result = [
        NicheMatch(niche=Niche.model_validate(by_id[n]), weight=round(count / total, 4))
        for n, count in sorted(votes.items(), key=lambda kv: (-kv[1], kv[0]))
        if n in by_id
    ]
    return result[: body.limit]


@app.get("/stats")
def stats(store: StoreDep) -> dict[str, Any]:
    niches = store.list_niches()
    by_trend = Counter(n["trend"] for n in niches)
    return {
        "niches": len(niches),
        "by_trend": {t.value: by_trend.get(t.value, 0) for t in Trend},
        "gaps": len(store.gaps(100)),
        "last_run": store.last_run(),
    }


def _update_gauges(result: dict[str, Any]) -> None:
    for trend, count in result["by_trend"].items():
        NICHES.labels(trend).set(count)
    GAPS.set(result["gaps"])
    last = result["last_run"]
    if last:
        LAST_RUN_AGE.set((datetime.now(UTC) - last["started_at"]).total_seconds() / 3600)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready(store: StoreDep) -> dict[str, str]:
    """Ready when the database answers and the niche tables exist (migration 0004)."""
    try:
        store.ready()
    except Exception as exc:  # any database problem means not ready
        raise HTTPException(503, f"database: {type(exc).__name__}") from exc
    return {"status": "ready"}


@app.get("/metrics")
def metrics(store: StoreDep) -> Response:
    with suppress(Exception):  # metrics must answer even when the database does not
        _update_gauges(stats(store))
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
