"""HTTP app for M2: routes plus /health, /ready and /metrics."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis import Redis
from sqlalchemy import text
from sqlalchemy.orm import Session

from .dependencies import get_redis, get_session
from .routes import router

app = FastAPI(title="IdeaGate M2 Profile, Session and Cache", version="0.1.0")
app.include_router(router)


@app.get("/health")
def health() -> dict[str, str]:
    """Process is alive."""
    return {"status": "ok"}


@app.get("/ready")
def ready(
    session: Annotated[Session, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> dict[str, str]:
    """Can serve now: Postgres and Redis both answer."""
    try:
        session.execute(text("SELECT 1"))
        redis.ping()
    except Exception as exc:  # any connection problem means not ready
        raise HTTPException(status_code=503, detail=f"dependency not reachable: {exc}") from exc
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
