"""M9 Validation agents: HTTP API.

POST /score      one dimension: computed features + model judgment, cites evidence or abstains
POST /estimate   build effort in person-hours (feasibility gate of M11)
GET  /rubrics    the rubric set version and each rubric's tag
/health, /ready, /metrics

Settings (environment): LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, LLM_REASONING_EFFORT,
LLM_PRICE_IN_PER_M, LLM_PRICE_OUT_PER_M, LLM_TIMEOUT_SECONDS, RUBRICS_DIR, ANALYST_URL.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from ideagate_common.llm import FallbackClient, LLMClient, OpenAICompatClient
from ideagate_common.schemas import (
    Dimension,
    EstimateRequest,
    EstimateResponse,
    ScoreRequest,
    ScoreResponse,
)

from .features import NicheSignal
from .rubrics import load_rubrics
from .scoring import Prices, Scorer

SCORES = Counter("scorer_scores_total", "Scores produced", ["dimension", "outcome"])
TOKENS = Counter("scorer_tokens_total", "Model tokens used", ["direction"])
COST = Counter("scorer_cost_usd_total", "Model cost in US dollars")
LATENCY = Histogram("scorer_latency_seconds", "Time per score", ["dimension"])
FALLBACKS = Gauge("scorer_model_fallbacks_total", "Scores the hosted model gave because M10 failed")

NICHE_DIMENSIONS = {Dimension.DEMAND_PAIN, Dimension.COMPETITION}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    env = os.environ.get
    rubrics = load_rubrics()  # fails start-up on a broken rubric file
    key, base, model = env("LLM_API_KEY", ""), env("LLM_BASE_URL", ""), env("LLM_MODEL", "")
    llm_http = httpx.AsyncClient(
        base_url=base.rstrip("/"),
        headers={"Authorization": f"Bearer {key}"},
        timeout=float(env("LLM_TIMEOUT_SECONDS", "25")),
    )
    analyst_url = env("ANALYST_URL", "").rstrip("/")
    analyst = httpx.AsyncClient(base_url=analyst_url, timeout=10) if analyst_url else None
    hosted = OpenAICompatClient(
        llm_http,
        model,
        env("LLM_REASONING_EFFORT", "low"),
        int(env("LLM_MAX_CONCURRENT", "3")),
    )
    # M10: the fine-tuned model, when deployed, scores first; the hosted model is the
    # fallback for invalid output or an outage (Project Guide 6.2).
    model_url = env("MODEL_URL", "").rstrip("/")
    model_http = (
        httpx.AsyncClient(base_url=model_url, timeout=float(env("MODEL_TIMEOUT_SECONDS", "60")))
        if model_url
        else None
    )
    llm: LLMClient = hosted
    if model_http is not None:
        tuned = OpenAICompatClient(model_http, env("MODEL_NAME", "scorer-lora@v1"), "", 1)
        fallback = FallbackClient(tuned, hosted)
        FALLBACKS.set_function(lambda: fallback.fallbacks)
        llm = fallback
    prices = Prices(float(env("LLM_PRICE_IN_PER_M", "0")), float(env("LLM_PRICE_OUT_PER_M", "0")))
    app.state.scorer = Scorer(llm, rubrics, prices)
    app.state.analyst = analyst
    app.state.configured = bool(key and base and model)
    try:
        yield
    finally:
        await llm_http.aclose()
        if model_http is not None:
            await model_http.aclose()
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


@app.post("/score")
async def score(body: ScoreRequest, scorer: ScorerDep, request: Request) -> ScoreResponse:
    niche = NicheSignal()
    if body.dimension in NICHE_DIMENSIONS and body.evidence:
        niche = await niche_signal(request, body.idea_text)
    with LATENCY.labels(body.dimension.value).time():
        result = await scorer.score(body, niche)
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


@app.get("/rubrics")
def rubrics(scorer: ScorerDep) -> dict[str, object]:
    return {
        "version": scorer.rubrics.version,
        "rubrics": {d.value: r.tag for d, r in scorer.rubrics.rubrics.items()},
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready", responses={503: {"description": "The model settings are missing"}})
def ready(request: Request) -> dict[str, str]:
    if not request.app.state.configured:
        raise HTTPException(503, "LLM_BASE_URL, LLM_API_KEY and LLM_MODEL must be set")
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
