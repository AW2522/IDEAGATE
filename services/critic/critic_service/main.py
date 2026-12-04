"""M12 Critic and Guardrails: HTTP API.

POST /check    claims with evidence ids -> supported or not, per claim
POST /screen   input rail for user text: blocks injection and harmful ideas, redacts contacts
/health, /ready, /metrics (blocked injections and claim outcomes for the dashboard)

Settings (environment): LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, LLM_REASONING_EFFORT,
LLM_PRICE_IN_PER_M, LLM_PRICE_OUT_PER_M, LLM_TIMEOUT_SECONDS.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

from ideagate_common.llm import OpenAICompatClient
from ideagate_common.schemas import CheckRequest, CheckResponse, ScreenRequest, ScreenResponse

from .checker import Checker
from .rails import screen as screen_text

CLAIMS = Counter("critic_claims_total", "Claims checked", ["outcome", "method"])
BLOCKED = Counter("guardrail_blocked_total", "User inputs blocked by the input rail", ["reason"])
REDACTED = Counter("guardrail_redactions_total", "Contact details removed from user input")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    env = os.environ.get
    key, base, model = env("LLM_API_KEY", ""), env("LLM_BASE_URL", ""), env("LLM_MODEL", "")
    http = httpx.AsyncClient(
        base_url=base.rstrip("/"),
        headers={"Authorization": f"Bearer {key}"},
        timeout=float(env("LLM_TIMEOUT_SECONDS", "25")),
    )
    app.state.checker = Checker(
        OpenAICompatClient(
            http,
            model,
            env("LLM_REASONING_EFFORT", "low"),
            int(env("LLM_MAX_CONCURRENT", "3")),
        )
    )
    app.state.prices = (
        float(env("LLM_PRICE_IN_PER_M", "0")),
        float(env("LLM_PRICE_OUT_PER_M", "0")),
    )
    app.state.configured = bool(key and base and model)
    try:
        yield
    finally:
        await http.aclose()


app = FastAPI(title="IdeaGate M12 Critic and Guardrails", version="0.1.0", lifespan=lifespan)


def get_checker(request: Request) -> Checker:
    checker: Checker = request.app.state.checker
    return checker


@app.post("/check")
async def check(
    body: CheckRequest, checker: Annotated[Checker, Depends(get_checker)], request: Request
) -> CheckResponse:
    out = await checker.check(body)
    price_in, price_out = getattr(request.app.state, "prices", (0.0, 0.0))
    out.cost_usd = round((out.tokens_in * price_in + out.tokens_out * price_out) / 1e6, 6)
    for r in out.results:
        CLAIMS.labels("supported" if r.supported else "rejected", r.method).inc()
    return out


@app.post("/screen")
def screen(body: ScreenRequest) -> ScreenResponse:
    out = screen_text(body)
    for reason in out.reasons:
        BLOCKED.labels(reason.split(":")[0]).inc()
    REDACTED.inc(out.redactions)
    return out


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
