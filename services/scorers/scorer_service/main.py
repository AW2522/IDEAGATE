"""M9 Validation agents: HTTP API.

POST /score      one dimension: computed features + model judgment, cites evidence or abstains
POST /estimate   build effort in person-hours (feasibility gate of M11)
POST /clarify    questions for a new idea whose answers change a computed feature (U5)
GET  /rubrics    the rubric set version and each rubric's tag
/health, /ready, /metrics

Settings (environment): LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, LLM_REASONING_EFFORT,
LLM_PRICE_IN_PER_M, LLM_PRICE_OUT_PER_M, LLM_TIMEOUT_SECONDS, RUBRICS_DIR, ANALYST_URL.

Two roles, one image:
- M9 (default). With MODEL_URL set, each score is asked of M10's POST /score first; when M10
  answers an error (invalid output twice, outage, timeout) the hosted model scores instead and
  the fallback is counted and logged (Project Guide 6.2).
- M10 API (SCORER_MODE=model). Runs beside llama.cpp in the M10 pod: LLM_BASE_URL is the local
  model, invalid output twice answers 502 instead of abstaining, /ready waits for the model.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from ideagate_common.llm import OpenAICompatClient
from ideagate_common.schemas import (
    ClarifyRequest,
    ClarifyResponse,
    Dimension,
    EstimateRequest,
    EstimateResponse,
    ScoreRequest,
    ScoreResponse,
)

from .clarify import questions
from .features import NicheSignal
from .rubrics import load_rubrics
from .scoring import ModelOutputError, Prices, Scorer

log = logging.getLogger("scorers")
SCORES = Counter("scorer_scores_total", "Scores produced", ["dimension", "outcome"])
TOKENS = Counter("scorer_tokens_total", "Model tokens used", ["direction"])
COST = Counter("scorer_cost_usd_total", "Model cost in US dollars")
LATENCY = Histogram("scorer_latency_seconds", "Time per score", ["dimension"])
FALLBACKS = Counter("scorer_model_fallbacks", "Scores the hosted model gave because M10 failed")

NICHE_DIMENSIONS = {Dimension.DEMAND_PAIN, Dimension.COMPETITION}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    env = os.environ.get
    rubrics = load_rubrics()  # fails start-up on a broken rubric file
    key, base, model = env("LLM_API_KEY", ""), env("LLM_BASE_URL", ""), env("LLM_MODEL", "")
    llm_http = httpx.AsyncClient(
        base_url=base.rstrip("/"),
        # M10's local model needs no key, and "Bearer " alone is not a valid header value.
        headers={"Authorization": f"Bearer {key}"} if key else {},
        timeout=float(env("LLM_TIMEOUT_SECONDS", "25")),
    )
    analyst_url = env("ANALYST_URL", "").rstrip("/")
    analyst = httpx.AsyncClient(base_url=analyst_url, timeout=10) if analyst_url else None
    model_role = env("SCORER_MODE", "") == "model"
    llm = OpenAICompatClient(
        llm_http,
        model,
        "" if model_role else env("LLM_REASONING_EFFORT", "low"),
        1 if model_role else int(env("LLM_MAX_CONCURRENT", "3")),
    )
    prices = Prices(float(env("LLM_PRICE_IN_PER_M", "0")), float(env("LLM_PRICE_OUT_PER_M", "0")))
    app.state.scorer = Scorer(llm, rubrics, prices, strict=model_role)
    app.state.analyst = analyst
    # M10 needs no key (a local model); M9 needs all three hosted-model settings.
    app.state.configured = bool(base and model and (key or model_role))
    # M10's llama.cpp answers GET /health with 200 once the weights are loaded.
    app.state.model_health = base.rstrip("/").removesuffix("/v1") + "/health" if model_role else ""
    model_url = env("MODEL_URL", "").rstrip("/")
    timeout = float(env("MODEL_TIMEOUT_SECONDS", "60"))
    app.state.m10 = httpx.AsyncClient(base_url=model_url, timeout=timeout) if model_url else None
    try:
        yield
    finally:
        await llm_http.aclose()
        if app.state.m10 is not None:
            await app.state.m10.aclose()
        if analyst is not None:
            await analyst.aclose()


app = FastAPI(title="IdeaGate M9 Validation agents", version="0.1.0", lifespan=lifespan)


def get_scorer(request: Request) -> Scorer:
    scorer: Scorer = request.app.state.scorer
    return scorer


ScorerDep = Annotated[Scorer, Depends(get_scorer)]


async def niche_signal(request: Request, idea: str) -> NicheSignal:
    """The idea's best-matching M7 niche. Optional: without M7 the features use zeros."""
    analyst: httpx.AsyncClient | None = getattr(request.app.state, "analyst", None)
    if analyst is None:
        return NicheSignal()
    try:
        response = await analyst.post("/niches/match", json={"text": idea[:500], "limit": 1})
        response.raise_for_status()
        matches = response.json()
    except (httpx.HTTPError, ValueError):
        return NicheSignal()
    if not matches:
        return NicheSignal()
    niche = matches[0]["niche"]
    return NicheSignal(
        growth=float(niche["growth"]),
        size=int(niche["size"]),
        saturated=niche["trend"] == "saturated",
        rising=niche["trend"] == "rising",
    )


async def score_with_m10(m10: httpx.AsyncClient, body: ScoreRequest) -> ScoreResponse | None:
    """M10's answer, or None when it failed (then the hosted model scores)."""
    try:
        response = await m10.post("/score", json=body.model_dump(mode="json"))
        response.raise_for_status()
        return ScoreResponse.model_validate(response.json())
    except (httpx.HTTPError, ValueError) as exc:
        FALLBACKS.inc()
        log.warning("M10 failed (%s): the hosted model scores instead", type(exc).__name__)
        return None


@app.post("/score", responses={502: {"description": "M10 role: invalid model output twice"}})
async def score(body: ScoreRequest, scorer: ScorerDep, request: Request) -> ScoreResponse:
    niche = NicheSignal()
    if body.dimension in NICHE_DIMENSIONS and body.evidence:
        niche = await niche_signal(request, body.idea_text)
    m10: httpx.AsyncClient | None = getattr(request.app.state, "m10", None)
    with LATENCY.labels(body.dimension.value).time():
        result = await score_with_m10(m10, body) if m10 is not None else None
        if result is None:
            try:
                result = await scorer.score(body, niche)
            except ModelOutputError as exc:
                raise HTTPException(502, str(exc)) from exc
    SCORES.labels(body.dimension.value, "abstained" if result.score.abstained else "scored").inc()
    TOKENS.labels("in").inc(result.tokens_in)
    TOKENS.labels("out").inc(result.tokens_out)
    COST.inc(result.cost_usd)
    return result


@app.post("/estimate")
async def estimate(body: EstimateRequest, scorer: ScorerDep) -> EstimateResponse:
    hours, reason, t_in, t_out = await scorer.estimate(body.idea_text, body.profile)
    cost = scorer.prices.cost(t_in, t_out)
    TOKENS.labels("in").inc(t_in)
    TOKENS.labels("out").inc(t_out)
    COST.inc(cost)
    return EstimateResponse(
        hours=hours, reason=reason, tokens_in=t_in, tokens_out=t_out, cost_usd=cost
    )


@app.post("/clarify")
def clarify(body: ClarifyRequest) -> ClarifyResponse:
    """Plain rules, no model call: free, instant and the same for the same input."""
    return ClarifyResponse(questions=questions(body.idea_text, body.profile))


@app.get("/rubrics")
def rubrics(scorer: ScorerDep) -> dict[str, object]:
    return {
        "version": scorer.rubrics.version,
        "rubrics": {d.value: r.tag for d, r in scorer.rubrics.rubrics.items()},
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready", responses={503: {"description": "Model settings missing or model loading"}})
async def ready(request: Request) -> dict[str, str]:
    if not request.app.state.configured:
        raise HTTPException(503, "LLM_BASE_URL, LLM_API_KEY and LLM_MODEL must be set")
    health_url: str = request.app.state.model_health
    if health_url:
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                loaded = (await client.get(health_url)).status_code == 200
        except httpx.HTTPError:
            loaded = False
        if not loaded:
            raise HTTPException(503, "the model is not loaded yet")
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
