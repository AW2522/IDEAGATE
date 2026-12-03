"""Contract tests: the gateway talks to the real M2 app in-process (SQLite + fake Redis).

This checks that the gateway and the profile service agree on paths and payloads,
without starting any server.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

os.environ.setdefault("JWT_SECRET", "test-secret-at-least-16-chars")
os.environ["AUTH_RATE_LIMIT_PER_MINUTE"] = "5"
os.environ["RATE_LIMIT_PER_MINUTE"] = "1000"

from fastapi import FastAPI  # noqa: E402

from gateway_api import ratelimit  # noqa: E402
from gateway_api.main import app as gateway_app  # noqa: E402
from gateway_api.upstream import (  # noqa: E402
    orchestrator_client,
    orchestrator_stream_factory,
    profiles_client,
    traces_client,
)
from ideagate_common.tracing import BudgetLimits  # noqa: E402
from orchestrator_service.agents import stub_agents  # noqa: E402
from orchestrator_service.clients import HttpServices  # noqa: E402
from orchestrator_service.main import app as m3_app  # noqa: E402
from orchestrator_service.runner import RetryPolicy  # noqa: E402
from orchestrator_service.workflows import Orchestrator, OrchestratorSettings  # noqa: E402
from profile_service import dependencies as m2_deps  # noqa: E402
from profile_service.main import app as m2_app  # noqa: E402
from profile_service.models import Base  # noqa: E402
from trace_service.main import app as m13_app  # noqa: E402
from trace_service.main import get_store  # noqa: E402
from trace_service.store import TraceStore  # noqa: E402
from verdict_engine.main import app as m11_app  # noqa: E402


def asgi(app: FastAPI, name: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://{name}")


def in_process(app: FastAPI, name: str) -> Callable[[], AsyncIterator[httpx.AsyncClient]]:
    async def dependency() -> AsyncIterator[httpx.AsyncClient]:
        async with asgi(app, name) as c:
            yield c

    return dependency


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    # A file database, not one shared in-memory connection: M13 receives trace steps of
    # parallel agents on several threads at once, as it does with Postgres in production.
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def m2_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    m2_app.dependency_overrides[m2_deps.get_session] = m2_session
    m2_redis = fakeredis.FakeRedis()
    m2_app.dependency_overrides[m2_deps.get_redis] = lambda: m2_redis

    async def in_process_m2() -> AsyncIterator[httpx.AsyncClient]:
        transport = httpx.ASGITransport(app=m2_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://m2") as c:
            yield c

    # M3 and M13, also in-process; M3 calls the real M2, M11 and M13 apps.
    store = TraceStore(engine, tmp_path / "traces")
    m13_app.dependency_overrides[get_store] = lambda: store
    services = HttpServices(asgi(m2_app, "m2"), asgi(m11_app, "m11"), asgi(m13_app, "m13"))
    m3_app.state.orchestrator = Orchestrator(
        services,
        stub_agents(),
        OrchestratorSettings(
            limits=BudgetLimits(max_steps=40, max_tokens=20000, max_cost_usd=0.5, max_pages=40),
            policy=RetryPolicy(timeout_s=2, retries=1, backoff_s=0),
            approval_timeout_s=10,
        ),
    )
    gateway_app.dependency_overrides[orchestrator_client] = in_process(m3_app, "m3")
    gateway_app.dependency_overrides[traces_client] = in_process(m13_app, "m13")
    gateway_app.dependency_overrides[orchestrator_stream_factory] = lambda: (
        lambda: asgi(m3_app, "m3")
    )

    gateway_redis = fakeredis.FakeRedis()
    gateway_app.dependency_overrides[profiles_client] = in_process_m2
    gateway_app.dependency_overrides[ratelimit.get_redis] = lambda: gateway_redis

    with TestClient(gateway_app) as c:
        yield c

    gateway_app.dependency_overrides.clear()
    m2_app.dependency_overrides.clear()
    m13_app.dependency_overrides.clear()


def signup(client: TestClient, email: str = "student@uni.edu") -> dict[str, str]:
    """Register and log in; return the Authorization header."""
    creds = {"email": email, "password": "correct-horse"}
    assert client.post("/auth/register", json=creds).status_code == 201
    token = client.post("/auth/login", json=creds).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


PROFILE = {
    "skills": ["python", "react"],
    "hours_per_week": 10,
    "weeks_available": 12,
    "team_size": 2,
    "compute": "laptop",
    "goal": "portfolio",
    "interests": ["education"],
}
