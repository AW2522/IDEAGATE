"""HTTP API for M13 traces (internal). The gateway exposes GET /runs/{id}/trace to users;
the orchestrator (M3) writes runs and steps here."""

from __future__ import annotations

import os
from datetime import datetime
from functools import lru_cache
from pathlib import Path as FsPath
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Response, status
from fastapi.responses import HTMLResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import Field
from sqlalchemy import create_engine

from ideagate_common.schemas import Strict, TraceRecord

from .dashboard import render_html, summarise
from .store import RUN_ID_PATTERN, RunExists, RunNotFound, TraceStore

STEPS = Counter("ideagate_trace_steps_total", "Trace steps stored", ["agent", "kind"])

RUN_NOT_FOUND = "run not found"
RunId = Annotated[str, Path(pattern=RUN_ID_PATTERN)]
RunStatus = Literal["running", "needs_approval", "done", "failed", "cancelled"]
Workflow = Literal["validate", "discover", "whatif", "challenge"]

app = FastAPI(title="IdeaGate M13 Traces", version="0.1.0")


@lru_cache(maxsize=1)
def get_store() -> TraceStore:
    """Settings come from the environment (ConfigMap/Secret on Kubernetes)."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL must be set")
    trace_dir = FsPath(os.environ.get("TRACE_DIR", "/data/traces"))
    return TraceStore(create_engine(url, pool_pre_ping=True), trace_dir)


Store = Annotated[TraceStore, Depends(get_store)]


class RunStart(Strict):
    run_id: str = Field(pattern=RUN_ID_PATTERN)
    user_id: str | None = None
    workflow: Workflow


class RunUpdate(Strict):
    status: RunStatus
    latency_ms: int | None = Field(default=None, ge=0)


class RunSummary(Strict):
    run_id: str
    user_id: str | None
    workflow: str
    status: str
    cost_usd: float
    latency_ms: int
    created_at: datetime


class RunTrace(Strict):
    run: RunSummary
    steps: list[TraceRecord]


def _owned_run(store: TraceStore, run_id: str, user_id: str | None) -> RunSummary:
    """A run that does not exist and a run of another user look the same: 404."""
    try:
        run = RunSummary.model_validate(store.get_run(run_id))
    except RunNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, RUN_NOT_FOUND) from exc
    if user_id is not None and run.user_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, RUN_NOT_FOUND)
    return run


@app.post("/runs", status_code=status.HTTP_201_CREATED)
def start_run(body: RunStart, store: Store) -> RunSummary:
    try:
        store.start_run(body.run_id, body.user_id, body.workflow)
    except RunExists as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "run already exists") from exc
    return _owned_run(store, body.run_id, None)


@app.patch("/runs/{run_id}")
def update_run(run_id: RunId, body: RunUpdate, store: Store) -> RunSummary:
    try:
        store.finish_run(run_id, body.status, body.latency_ms)
    except RunNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, RUN_NOT_FOUND) from exc
    return _owned_run(store, run_id, None)


@app.post("/runs/{run_id}/steps", status_code=status.HTTP_204_NO_CONTENT)
def add_step(run_id: RunId, record: TraceRecord, store: Store) -> Response:
    if record.run_id != run_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "run_id does not match path")
    try:
        store.append_step(record)
    except RunNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, RUN_NOT_FOUND) from exc
    STEPS.labels(record.agent, record.kind).inc()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/runs/{run_id}/trace")
def get_trace(
    run_id: RunId, store: Store, user_id: Annotated[str | None, Query()] = None
) -> RunTrace:
    run = _owned_run(store, run_id, user_id)
    return RunTrace(run=run, steps=store.read_steps(run_id))


@app.get("/runs")
def list_runs(
    store: Store,
    user_id: Annotated[str, Query(min_length=1)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[RunSummary]:
    return [RunSummary.model_validate(r) for r in store.list_runs(user_id, limit)]


DashboardLimit = Annotated[int, Query(ge=1, le=1000)]


def _dashboard(store: TraceStore, limit: int) -> dict[str, Any]:
    runs = store.recent_runs(limit)
    steps = {str(r["run_id"]): store.read_steps(str(r["run_id"])) for r in runs}
    return summarise(runs, steps)


@app.get("/dashboard")
def dashboard(store: Store, limit: DashboardLimit = 200) -> dict[str, Any]:
    """AgenticOps numbers over the newest `limit` runs (internal; not exposed by M1)."""
    return _dashboard(store, limit)


@app.get("/dashboard.html", response_class=HTMLResponse)
def dashboard_page(store: Store, limit: DashboardLimit = 200) -> str:
    return render_html(_dashboard(store, limit))


@app.get("/health")
def health() -> dict[str, str]:
    """Process is alive."""
    return {"status": "ok"}


@app.get("/ready")
def ready(store: Store) -> dict[str, str]:
    """Can serve now: the index table answers and the trace folder is writable."""
    try:
        store.check_ready()
    except Exception as exc:  # any storage problem means not ready
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"storage: {exc}") from exc
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
