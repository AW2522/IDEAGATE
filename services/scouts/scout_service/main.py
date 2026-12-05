"""HTTP API for M4 scouts (internal). M3 calls it during a Discover run; the scheduled
bulk runs use job.py instead.

POST /scout/{source}  one on-demand query: saved like a scheduled run, items returned
GET  /stats           how many raw items each source has
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import Field
from sqlalchemy import create_engine, text

from ideagate_common.schemas import Source, SourceItem, Strict

from .config import ScoutQuery, ScoutsConfig, load_config
from .scout import Scout, ScoutReport
from .settings import Settings
from .store import RawItemStore
from .tools_client import ToolsClient


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings.from_env()
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    client = httpx.AsyncClient(base_url=settings.tools_url, timeout=settings.tools_timeout_seconds)
    app.state.config = load_config(settings.config_path)
    app.state.store = RawItemStore(engine)
    app.state.scout = Scout(ToolsClient(client), app.state.store, settings.snapshot_dir)
    try:
        yield
    finally:
        await client.aclose()
        engine.dispose()


app = FastAPI(title="IdeaGate M4 Scouts", version="0.1.0", lifespan=lifespan)


def get_scout(request: Request) -> Scout:
    scout: Scout = request.app.state.scout
    return scout


def get_config(request: Request) -> ScoutsConfig:
    config: ScoutsConfig = request.app.state.config
    return config


ScoutDep = Annotated[Scout, Depends(get_scout)]


class OnDemandIn(Strict):
    """Smaller limits than a scheduled run: this answers a user's run while they wait."""

    query: str = Field(default="", max_length=200)
    limit: int = Field(default=20, ge=1, le=200)
    days: int | None = Field(default=None, ge=1, le=3650)


class OnDemandOut(Strict):
    report: ScoutReport
    items: list[SourceItem]


@app.post("/scout/{source}")
async def scout_now(
    source: Source,
    body: OnDemandIn,
    scout: ScoutDep,
    x_run_id: Annotated[str | None, Header(pattern=r"^[A-Za-z0-9_-]{1,64}$")] = None,
) -> OnDemandOut:
    """X-Run-Id (the user's run) is passed on to M5, which charges it to the run budget."""
    query = ScoutQuery(query=body.query, limit=body.limit, days=body.days)
    report, items = await scout.run(source, [query], x_run_id)
    if not report.ok:
        raise HTTPException(502, "; ".join(report.errors))
    return OnDemandOut(report=report, items=items)


@app.get("/stats")
def stats(
    scout: ScoutDep, config: Annotated[ScoutsConfig, Depends(get_config)]
) -> dict[str, object]:
    counts = scout.store.counts()
    return {"config_version": config.version, "total": sum(counts.values()), "by_source": counts}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
def ready(scout: ScoutDep) -> dict[str, str]:
    """Ready when the database answers. M5 is not checked: an M5 outage makes single
    calls fail with 502, which is clearer than taking the scouts out of service."""
    try:
        with scout.store.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # any database problem means not ready
        raise HTTPException(503, f"database: {type(exc).__name__}") from exc
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
