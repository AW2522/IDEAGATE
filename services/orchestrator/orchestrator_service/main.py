"""HTTP API for M3 (internal; the gateway adds the user id from the login token).

Starting a run answers 202 at once with the run id; the run continues in the background.
Progress: GET /runs/{id} (a snapshot) or GET /runs/{id}/events (a live SSE stream).
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, HTTPException, Path, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import Field, model_validator

from ideagate_common.schemas import Dimension, Objection, Strict
from ideagate_common.tracing import BudgetLimits

from .agents import (
    HttpCritic,
    HttpEstimator,
    HttpGenerator,
    HttpGuard,
    HttpNicheAnalyst,
    HttpRetriever,
    HttpScorer,
    HttpScout,
    stub_agents,
)
from .clients import HttpServices, UpstreamError
from .settings import get_settings
from .workflows import Orchestrator, Run, RunConflict, RunNotFound

log = logging.getLogger("orchestrator")

RUNS_STARTED = Counter("ideagate_runs_started_total", "Runs started", ["workflow"])

RUN_ID = r"^run_[a-f0-9]{12}$"
RunId = Annotated[str, Path(pattern=RUN_ID)]
UserId = Annotated[str, Query(min_length=1, max_length=32)]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()

    def client(url: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=url, timeout=settings.upstream_timeout_seconds)

    services = HttpServices(
        client(settings.profiles_url), client(settings.verdict_url), client(settings.traces_url)
    )
    agents = stub_agents()  # replaced one by one as the real modules arrive
    scouts = None
    if settings.scouts_url:
        # Real M4 scouts. A scout call waits on public sources, so it gets the agent
        # timeout, not the short timeout used between our own services.
        scouts = httpx.AsyncClient(
            base_url=settings.scouts_url, timeout=settings.orchestrator.policy.timeout_s
        )
        agents.scouts = [HttpScout(source, scouts) for source in ("hn", "github", "yc")]
    kb = None
    if settings.kb_url:
        # Real M6 retrieval (embedding + rerank on the CPU): the agent timeout as well.
        kb = httpx.AsyncClient(
            base_url=settings.kb_url, timeout=settings.orchestrator.policy.timeout_s
        )
        agents.retriever = HttpRetriever(kb)
    scorers = None
    if settings.scorers_url:
        # Real M9 scorers (one hosted-model call each): the agent timeout as well.
        scorers = httpx.AsyncClient(
            base_url=settings.scorers_url, timeout=4 * settings.orchestrator.policy.timeout_s
        )
        agents.scorers = [HttpScorer(d, scorers) for d in Dimension]
        agents.estimator = HttpEstimator(scorers)
        agents.rubrics_version = settings.rubrics_version
    critic = None
    if settings.critic_url:
        # Real M12: input rail before retrieval, claim check for challenges.
        critic = httpx.AsyncClient(
            base_url=settings.critic_url, timeout=3 * settings.orchestrator.policy.timeout_s
        )
        agents.critic = HttpCritic(critic)
        agents.guard = HttpGuard(critic)
    analyst = None
    if settings.analyst_url:
        analyst = httpx.AsyncClient(
            base_url=settings.analyst_url, timeout=settings.upstream_timeout_seconds
        )
        agents.niche_analyst = HttpNicheAnalyst(analyst)
    generator = None
    if settings.generator_url:
        # The debate makes several model calls in a row: allow a few agent timeouts.
        generator = httpx.AsyncClient(
            base_url=settings.generator_url, timeout=10 * settings.orchestrator.policy.timeout_s
        )
        agents.generator = HttpGenerator(generator)
    orchestrator = Orchestrator(services, agents, settings.orchestrator)
    app.state.orchestrator = orchestrator
    app.state.scorers = scorers  # None: no M9, so no clarifying questions
    try:
        yield
    finally:
        orchestrator.shutdown()
        await services.aclose()
        for extra in (scouts, kb, scorers, critic, analyst, generator):
            if extra is not None:
                await extra.aclose()


app = FastAPI(title="IdeaGate M3 Orchestrator", version="0.1.0", lifespan=lifespan)


def get_orchestrator(request: Request) -> Orchestrator:
    orchestrator: Orchestrator = request.app.state.orchestrator
    return orchestrator


Orch = Annotated[Orchestrator, Depends(get_orchestrator)]


# ----------------------------------------------------------------- bodies


class BudgetIn(Strict):
    """A user may lower the run budget (never raise it: going over needs approval)."""

    max_steps: int | None = Field(default=None, ge=1)
    max_tokens: int | None = Field(default=None, ge=1)
    max_cost_usd: float | None = Field(default=None, ge=0)
    max_pages: int | None = Field(default=None, ge=0)

    def within(self, limits: BudgetLimits) -> BudgetLimits:
        def lower(asked: float | None, limit: float) -> float:
            return limit if asked is None else min(asked, limit)

        return replace(
            limits,
            max_steps=int(lower(self.max_steps, limits.max_steps)),
            max_tokens=int(lower(self.max_tokens, limits.max_tokens)),
            max_cost_usd=lower(self.max_cost_usd, limits.max_cost_usd),
            max_pages=int(lower(self.max_pages, limits.max_pages)),
        )


class ValidateIn(Strict):
    user_id: str = Field(min_length=1, max_length=32)
    idea_id: str = Field(pattern=r"^idea_[a-f0-9]{12}$")
    version: int = Field(ge=1, le=1000)
    use_cache: bool = True
    budget: BudgetIn | None = None


class ClarifyIn(Strict):
    user_id: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=10, max_length=5000)


class DiscoverIn(Strict):
    user_id: str = Field(min_length=1, max_length=32)
    budget: BudgetIn | None = None


class DecisionIn(Strict):
    user_id: str = Field(min_length=1, max_length=32)
    approve: bool


class WhatIfIn(Strict):
    user_id: str = Field(min_length=1, max_length=32)
    score_changes: dict[Dimension, float] = Field(default_factory=dict)
    estimated_hours: float | None = Field(default=None, ge=0)
    remove_risk_blockers: bool = False

    @model_validator(mode="after")
    def one_change(self) -> WhatIfIn:
        if any(not 0 <= v <= 5 for v in self.score_changes.values()):
            raise ValueError("changed scores must be between 0 and 5")
        if not (
            self.score_changes or self.estimated_hours is not None or self.remove_risk_blockers
        ):
            raise ValueError("a what-if needs at least one change")
        return self


class ChallengeIn(Strict):
    user_id: str = Field(min_length=1, max_length=32)
    objection: Objection


# ----------------------------------------------------------------- helpers


def _limits(budget: BudgetIn | None) -> BudgetLimits | None:
    default = get_settings().orchestrator.limits
    return budget.within(default) if budget else None


def _upstream(exc: UpstreamError) -> HTTPException:
    if exc.status == 404:
        return HTTPException(status.HTTP_404_NOT_FOUND, f"{exc.service}: {exc.detail}")
    if 400 <= exc.status < 500:
        return HTTPException(exc.status, exc.detail)
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"{exc.service} unavailable")


def _get(orch: Orchestrator, run_id: str, user_id: str) -> Run:
    try:
        return orch.get(run_id, user_id)
    except RunNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "run not found") from exc


def _started(run: Run) -> dict[str, Any]:
    RUNS_STARTED.labels(run.workflow.value).inc()
    return run.snapshot()


# ------------------------------------------------------------------ routes


@app.post("/runs/validate", status_code=status.HTTP_202_ACCEPTED)
async def validate(body: ValidateIn, orch: Orch) -> dict[str, Any]:
    try:
        run = await orch.start_validate(
            body.user_id, body.idea_id, body.version, _limits(body.budget), body.use_cache
        )
    except UpstreamError as exc:
        raise _upstream(exc) from exc
    return _started(run)


@app.post("/clarify")
async def clarify(body: ClarifyIn, orch: Orch, request: Request) -> dict[str, Any]:
    """U5: questions for a new idea whose answers change the result (M9 decides which)."""
    scorers: httpx.AsyncClient | None = getattr(request.app.state, "scorers", None)
    if scorers is None:
        return {"questions": []}
    try:
        profile, _ = await orch.services.get_profile(body.user_id)
    except UpstreamError as exc:
        raise _upstream(exc) from exc
    payload = {"idea_text": body.text, "profile": profile.model_dump(mode="json")}
    try:
        response = await scorers.post("/clarify", json=payload)
        response.raise_for_status()
    except httpx.HTTPError as exc:  # optional step: the user can still validate
        log.warning("clarify failed: %s", exc)
        return {"questions": []}
    out: dict[str, Any] = response.json()
    return out


@app.post("/runs/discover", status_code=status.HTTP_202_ACCEPTED)
async def discover(body: DiscoverIn, orch: Orch) -> dict[str, Any]:
    try:
        run = await orch.start_discover(body.user_id, _limits(body.budget))
    except UpstreamError as exc:
        raise _upstream(exc) from exc
    return _started(run)


@app.get("/runs/{run_id}")
async def get_run(run_id: RunId, user_id: UserId, orch: Orch) -> dict[str, Any]:
    return _get(orch, run_id, user_id).snapshot()


@app.post("/runs/{run_id}/approval")
async def approval(run_id: RunId, body: DecisionIn, orch: Orch) -> dict[str, Any]:
    _get(orch, run_id, body.user_id)
    try:
        run = await orch.decide(run_id, body.user_id, body.approve)
    except RunConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return run.snapshot()


@app.post("/runs/{run_id}/whatif", status_code=status.HTTP_202_ACCEPTED)
async def whatif(run_id: RunId, body: WhatIfIn, orch: Orch) -> dict[str, Any]:
    _get(orch, run_id, body.user_id)
    try:
        run = await orch.start_whatif(
            body.user_id,
            run_id,
            body.score_changes,
            body.estimated_hours,
            body.remove_risk_blockers,
        )
    except RunConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except UpstreamError as exc:
        raise _upstream(exc) from exc
    return _started(run)


@app.post("/runs/{run_id}/challenge", status_code=status.HTTP_202_ACCEPTED)
async def challenge(run_id: RunId, body: ChallengeIn, orch: Orch) -> dict[str, Any]:
    _get(orch, run_id, body.user_id)
    try:
        run = await orch.start_challenge(body.user_id, run_id, body.objection)
    except RunConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except UpstreamError as exc:
        raise _upstream(exc) from exc
    return _started(run)


@app.get("/runs/{run_id}/events")
async def events(run_id: RunId, user_id: UserId, orch: Orch) -> StreamingResponse:
    """Server-Sent Events: every state change and agent step, until the run ends."""
    run = _get(orch, run_id, user_id)

    async def stream() -> AsyncIterator[str]:
        async for event in run.follow():
            if event is None:
                yield ": keep-alive\n\n"
            else:
                yield f"id: {event['seq']}\nevent: {event['type']}\ndata: {json.dumps(event)}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/health")
def health() -> dict[str, str]:
    """Process is alive."""
    return {"status": "ok"}


@app.get("/ready")
async def ready(orch: Orch) -> dict[str, str]:
    """Can serve now: the verdict engine answers (traces are best-effort)."""
    try:
        await orch.services.engine_versions()
    except UpstreamError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
