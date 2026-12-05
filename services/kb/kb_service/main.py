"""HTTP API of the knowledge base (M6, internal). M3's retriever and later M7/M9 call it.

POST /search        hybrid search; hits are citable EvidenceItems (`card_x#cN`)
GET  /cards/{id}    one idea card with its chunks
GET  /stats         freshness and coverage (also exported as Prometheus gauges)
GET  /drift         drift report: stale sources, fewer new items, verdict shares moved
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Gauge, Histogram, generate_latest
from pydantic import Field
from sqlalchemy import create_engine, text

from ideagate_common.schemas import EvidenceItem, Strict

from .drift import drift_report
from .inference import OnnxEmbedder, OnnxReranker
from .search import Searcher
from .settings import Settings
from .store import Filters, KbStore

SEARCH_SECONDS = Histogram(
    "ideagate_kb_search_seconds",
    "Search latency",
    ["rerank"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 5),
)
CARDS = Gauge("ideagate_kb_cards", "Idea cards (duplicates excluded)", ["source"])
NEWEST_AGE = Gauge(
    "ideagate_kb_newest_published_age_days",
    "Days since the newest card was published",
    ["source"],
)
LAST_INGEST_AGE = Gauge(
    "ideagate_kb_last_ingest_age_hours", "Hours since the last successful ingestion started"
)
TAGGED_SHARE = Gauge("ideagate_kb_niche_tagged_share", "Share of cards with a niche tag")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings.from_env()
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    store = KbStore(engine)
    app.state.store = store
    app.state.searcher = Searcher(
        store,
        OnnxEmbedder(settings.models_dir, threads=settings.threads),
        OnnxReranker(settings.models_dir, threads=settings.threads),
    )
    try:
        yield
    finally:
        engine.dispose()


app = FastAPI(title="IdeaGate M6 Knowledge Base", version="0.1.0", lifespan=lifespan)


def get_searcher(request: Request) -> Searcher:
    searcher: Searcher = request.app.state.searcher
    return searcher


def get_store(request: Request) -> KbStore:
    store: KbStore = request.app.state.store
    return store


StoreDep = Annotated[KbStore, Depends(get_store)]


class SearchIn(Strict):
    query: str = Field(min_length=2, max_length=500)
    limit: int = Field(default=10, ge=1, le=50)
    sources: list[str] = Field(default_factory=list, max_length=5)
    niches: list[str] = Field(default_factory=list, max_length=10)
    published_after: date | None = None
    published_before: date | None = None
    rerank: bool = True


class SearchHit(Strict):
    evidence: EvidenceItem
    name: str
    score: float
    fused: float
    niche_tags: list[str]


class SearchOut(Strict):
    query: str
    count: int
    hits: list[SearchHit]


@app.post("/search")
def search(body: SearchIn, searcher: Annotated[Searcher, Depends(get_searcher)]) -> SearchOut:
    filters = Filters(
        sources=tuple(body.sources),
        niches=tuple(body.niches),
        published_after=body.published_after,
        published_before=body.published_before,
    )
    started = time.perf_counter()
    hits = searcher.search(body.query, limit=body.limit, filters=filters, rerank=body.rerank)
    SEARCH_SECONDS.labels(str(body.rerank).lower()).observe(time.perf_counter() - started)
    return SearchOut(
        query=body.query,
        count=len(hits),
        hits=[
            SearchHit(
                evidence=h.evidence,
                name=h.name,
                score=h.score,
                fused=h.fused,
                niche_tags=h.niche_tags,
            )
            for h in hits
        ],
    )


@app.get("/cards/{card_id}")
def card(card_id: str, store: StoreDep) -> dict[str, Any]:
    if not card_id.startswith("card_") or len(card_id) > 32:
        raise HTTPException(404, "card not found")
    found = store.card(card_id)
    if found is None:
        raise HTTPException(404, "card not found")
    return found


def _update_gauges(stats: dict[str, Any], today: date) -> None:
    for source, info in stats["by_source"].items():
        CARDS.labels(source).set(info["cards"])
        if info["newest_published"]:
            age = (today - date.fromisoformat(info["newest_published"])).days
            NEWEST_AGE.labels(source).set(age)
    TAGGED_SHARE.set(stats["niche_coverage"]["tagged_share"])
    last = stats["last_ingest"]
    if last and last.get("status") == "ok":
        started = datetime.fromisoformat(last["started_at"])
        LAST_INGEST_AGE.set((datetime.now(UTC) - started).total_seconds() / 3600)


@app.get("/stats")
def stats(store: StoreDep) -> dict[str, Any]:
    today = datetime.now(UTC).date()
    result = store.stats(today=today)
    _update_gauges(result, today)
    return result


@app.get("/drift")
def drift(store: StoreDep) -> dict[str, Any]:
    """Freshness, coverage and verdict-distribution drift (also printed after each ingest)."""
    return drift_report(store)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready(store: StoreDep) -> dict[str, str]:
    """Ready when the database answers and the knowledge-base tables exist."""
    try:
        with store.engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM idea_cards LIMIT 1"))
    except Exception as exc:  # any database problem means not ready
        raise HTTPException(503, f"database: {type(exc).__name__}") from exc
    return {"status": "ready"}


@app.get("/metrics")
def metrics(store: StoreDep) -> Response:
    try:
        today = datetime.now(UTC).date()
        _update_gauges(store.stats(today=today), today)
    except Exception:  # metrics must answer even when the database does not  # noqa: S110
        pass
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
