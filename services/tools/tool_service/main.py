"""HTTP API for M5, the only module that reaches the internet (internal, never public).

POST /fetch               one allow-listed page as sanitised text
POST /connectors/{source} structured, sanitised items from hn | github | yc
GET  /budget/{run_id}     what a run has spent of its M5 budget (requests, bytes)

A caller names its run with the X-Run-Id header; M5 then holds the run to the budget in
config/tools.yaml (`run_budget`) and answers 429 once it is used.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import Field
from redis.asyncio import Redis

from ideagate_common.schemas import Source, SourceItem, Strict

from .config import get_config
from .connectors import CONNECTORS
from .fetcher import Fetcher, FetchError, current_run
from .sanitiser import clean

INJECTIONS = Counter(
    "ideagate_tool_injections_removed_total", "Model-directed phrases removed", ["source"]
)
TEXT_TYPES = ("text/html", "text/plain", "application/json", "application/xhtml+xml")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    user_agent = os.environ.get("SCOUT_USER_AGENT", "").strip()
    if not user_agent:
        raise RuntimeError("SCOUT_USER_AGENT must be set (a clear, contactable User-Agent)")
    redis = Redis.from_url(os.environ.get("REDIS_URL", "redis://redis:6379/0"))
    client = httpx.AsyncClient()
    app.state.fetcher = Fetcher(get_config(), redis, client, user_agent)
    try:
        yield
    finally:
        await client.aclose()
        await redis.aclose()


app = FastAPI(title="IdeaGate M5 Tool Layer", version="0.1.0", lifespan=lifespan)


def get_fetcher(request: Request) -> Fetcher:
    fetcher: Fetcher = request.app.state.fetcher
    return fetcher


FetcherDep = Annotated[Fetcher, Depends(get_fetcher)]
RUN_ID = r"^[A-Za-z0-9_-]{1,64}$"


async def run_scope(x_run_id: Annotated[str | None, Header(pattern=RUN_ID)] = None) -> str | None:
    """Charge this request's network use to the caller's run (if it names one)."""
    current_run.set(x_run_id)
    return x_run_id


RunScope = Annotated[str | None, Depends(run_scope)]


@app.exception_handler(FetchError)
async def fetch_error(request: Request, exc: FetchError) -> JSONResponse:
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return JSONResponse({"detail": exc.detail}, status_code=exc.status, headers=headers)


# ------------------------------------------------------------------- fetch


class FetchIn(Strict):
    url: str = Field(min_length=8, max_length=2000)


class FetchOut(Strict):
    url: str
    final_url: str
    status_code: int
    content_type: str
    text: str
    cached: bool
    injections_removed: int
    fetched_at: datetime


@app.post("/fetch")
async def fetch(body: FetchIn, fetcher: FetcherDep, _run: RunScope) -> FetchOut:
    result = await fetcher.get(body.url)
    content_type = result.content_type.split(";")[0].strip().lower()
    if content_type not in TEXT_TYPES:
        raise HTTPException(415, f"content type {content_type or '?'} is not text")
    text, removed = clean(result.body.decode("utf-8", "replace"), is_html="html" in content_type)
    INJECTIONS.labels("fetch").inc(removed)
    return FetchOut(
        url=result.url,
        final_url=result.final_url,
        status_code=result.status_code,
        content_type=content_type,
        text=text,
        cached=result.cached,
        injections_removed=removed,
        fetched_at=result.fetched_at,
    )


# -------------------------------------------------------------- connectors


class ConnectorIn(Strict):
    query: str = Field(default="", max_length=200)
    limit: int = Field(default=50, ge=1, le=10000)
    days: int | None = Field(default=None, ge=1, le=3650, description="Only items this recent")


class ConnectorOut(Strict):
    source: Source
    count: int
    injections_removed: int
    items: list[SourceItem]


@app.post("/connectors/{source}")
async def connector(
    source: Source, body: ConnectorIn, fetcher: FetcherDep, _run: RunScope
) -> ConnectorOut:
    items = await CONNECTORS[source](fetcher, body.query, body.limit, body.days)
    removed = sum(i.injections_removed for i in items)
    INJECTIONS.labels(source.value).inc(removed)
    return ConnectorOut(source=source, count=len(items), injections_removed=removed, items=items)


@app.get("/budget/{run_id}")
async def budget(
    run_id: Annotated[str, Path(pattern=RUN_ID)], fetcher: FetcherDep
) -> dict[str, int]:
    return await fetcher.usage(run_id)


# ------------------------------------------------------------------ health


@app.get("/health")
def health() -> dict[str, str]:
    """Process is alive."""
    return {"status": "ok"}


@app.get("/ready")
async def ready(fetcher: FetcherDep) -> dict[str, str]:
    """Can serve now: Redis (rate limits and cache) answers. Without it M5 must not fetch,
    because it could no longer keep to the per-host limits."""
    try:
        await fetcher.redis.ping()
    except Exception as exc:  # any Redis problem means not ready
        raise HTTPException(503, f"redis: {exc}") from exc
    return {"status": "ready", "config_version": fetcher.config.version}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
