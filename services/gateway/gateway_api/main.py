"""Gateway app: routes, CORS, request metrics, /health, /ready, /metrics."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from .routes import auth_router, router
from .settings import get_settings
from .upstream import profiles_client

REQUESTS = Counter(
    "ideagate_gateway_requests_total", "Requests by route and status", ["route", "status"]
)
LATENCY = Histogram("ideagate_gateway_request_seconds", "Request latency", ["route"])

app = FastAPI(title="IdeaGate M1 API Gateway", version="0.1.0")
app.include_router(auth_router)
app.include_router(router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(get_settings().cors_origins),
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def record_metrics(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    start = time.perf_counter()
    response = await call_next(request)
    # Label by route template (/ideas/{idea_id}), not the raw path, to keep labels few.
    route = getattr(request.scope.get("route"), "path", "unmatched")
    REQUESTS.labels(route=route, status=str(response.status_code)).inc()
    LATENCY.labels(route=route).observe(time.perf_counter() - start)
    return response


@app.get("/health")
def health() -> dict[str, str]:
    """Process is alive."""
    return {"status": "ok"}


@app.get("/ready")
async def ready(
    profiles: Annotated[httpx.AsyncClient, Depends(profiles_client)],
) -> dict[str, str]:
    """Can serve now: the profile service answers its own readiness check."""
    try:
        resp = await profiles.get("/ready")
    except httpx.HTTPError as exc:
        raise HTTPException(503, "profile service unreachable") from exc
    if resp.status_code != 200:
        raise HTTPException(503, "profile service not ready")
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
