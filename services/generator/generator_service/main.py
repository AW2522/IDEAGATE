"""M8 Idea Generator: HTTP API.

POST /generate   ideas from the M7 gaps after the Ideator / Skeptic / Critic debate
/health, /ready, /metrics

Settings (environment): LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, LLM_REASONING_EFFORT,
LLM_PRICE_IN_PER_M, LLM_PRICE_OUT_PER_M, LLM_TIMEOUT_SECONDS, ANALYST_URL, KB_URL, CRITIC_URL.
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
from ideagate_common.schemas import GenerateRequest, GenerateResponse

from .debate import Debate
from .sources import HttpSources

IDEAS = Counter("generator_ideas_total", "Ideas after the debate", ["outcome"])
TOKENS = Counter("generator_tokens_total", "Model tokens used", ["direction"])


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    env = os.environ.get
    key, base, model = env("LLM_API_KEY", ""), env("LLM_BASE_URL", ""), env("LLM_MODEL", "")
    urls = {
        name: env(f"{name.upper()}_URL", "").rstrip("/") for name in ("analyst", "kb", "critic")
    }
    timeout = float(env("LLM_TIMEOUT_SECONDS", "25"))
    llm_http = httpx.AsyncClient(
        base_url=base.rstrip("/"), headers={"Authorization": f"Bearer {key}"}, timeout=timeout
    )
    clients = {name: httpx.AsyncClient(base_url=url, timeout=timeout) for name, url in urls.items()}
    llm = OpenAICompatClient(
        llm_http,
        model,
        env("LLM_REASONING_EFFORT", "low"),
        int(env("LLM_MAX_CONCURRENT", "3")),
    )
    app.state.debate = Debate(
        llm, HttpSources(clients["analyst"], clients["kb"], clients["critic"])
    )
    app.state.prices = (
        float(env("LLM_PRICE_IN_PER_M", "0")),
        float(env("LLM_PRICE_OUT_PER_M", "0")),
    )
    app.state.configured = bool(key and base and model and all(urls.values()))
    try:
        yield
    finally:
        await llm_http.aclose()
        for client in clients.values():
            await client.aclose()


app = FastAPI(title="IdeaGate M8 Idea Generator", version="0.1.0", lifespan=lifespan)


def get_debate(request: Request) -> Debate:
    debate: Debate = request.app.state.debate
    return debate


@app.post("/generate", responses={502: {"description": "A source service failed"}})
async def generate(
    body: GenerateRequest, debate: Annotated[Debate, Depends(get_debate)], request: Request
) -> GenerateResponse:
    try:
        out = await debate.run(body)
    except httpx.HTTPError as exc:  # M6, M7 or M12 unavailable
        raise HTTPException(502, f"a source service failed: {type(exc).__name__}") from exc
    price_in, price_out = getattr(request.app.state, "prices", (0.0, 0.0))
    out.cost_usd = round((out.tokens_in * price_in + out.tokens_out * price_out) / 1e6, 6)
    IDEAS.labels("survived").inc(len(out.ideas))
    IDEAS.labels("dropped").inc(out.dropped)
    TOKENS.labels("in").inc(out.tokens_in)
    TOKENS.labels("out").inc(out.tokens_out)
    return out


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready", responses={503: {"description": "Settings are missing"}})
def ready(request: Request) -> dict[str, str]:
    if not request.app.state.configured:
        raise HTTPException(503, "LLM settings and ANALYST_URL, KB_URL, CRITIC_URL must be set")
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
