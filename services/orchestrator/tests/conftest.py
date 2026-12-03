"""M3 tests against the real M2, M11 and M13 apps, in-process.

SQLite stands in for Postgres (one shared database, as in production), fakeredis for
Redis and a temporary folder for the trace volume. No server is started.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import fakeredis
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

os.environ.setdefault("JWT_SECRET", "test-secret-at-least-16-chars")

from ideagate_common.tracing import BudgetLimits  # noqa: E402
from orchestrator_service.agents import stub_agents  # noqa: E402
from orchestrator_service.clients import HttpServices  # noqa: E402
from orchestrator_service.main import app as m3_app  # noqa: E402
from orchestrator_service.main import get_orchestrator  # noqa: E402
from orchestrator_service.runner import RetryPolicy  # noqa: E402
from orchestrator_service.workflows import Orchestrator, OrchestratorSettings  # noqa: E402
from profile_service import dependencies as m2_deps  # noqa: E402
from profile_service.main import app as m2_app  # noqa: E402
from profile_service.models import Base  # noqa: E402
from trace_service.main import app as m13_app  # noqa: E402
from trace_service.main import get_store  # noqa: E402
from trace_service.store import TraceStore  # noqa: E402
from verdict_engine.main import app as m11_app  # noqa: E402

LIMITS = BudgetLimits(max_steps=40, max_tokens=20000, max_cost_usd=0.5, max_pages=40)

PROFILE = {
    "skills": ["python", "react"],
    "hours_per_week": 10,
    "weeks_available": 12,
    "team_size": 2,
    "compute": "laptop",
    "goal": "portfolio",
    "interests": ["education", "health"],
}
IDEA = {
    "title": "Study group matcher",
    "text": "Match university students into study groups by course, schedule and level.",
}


@dataclass
class World:
    m2: TestClient
    m3: TestClient
    orchestrator: Orchestrator
    user_id: str
    idea_id: str

    def start_validate(self, **extra: Any) -> dict[str, Any]:
        body = {"user_id": self.user_id, "idea_id": self.idea_id, "version": 1, **extra}
        r = self.m3.post("/runs/validate", json=body)
        assert r.status_code == 202, r.text
        result: dict[str, Any] = r.json()
        return result

    def wait(self, run_id: str, *states: str, user_id: str | None = None) -> dict[str, Any]:
        """Poll until the run reaches one of `states` (or a terminal state)."""
        wanted = set(states) | {"done", "failed", "cancelled"}
        deadline = time.monotonic() + 15
        while True:
            r = self.m3.get(f"/runs/{run_id}", params={"user_id": user_id or self.user_id})
            assert r.status_code == 200, r.text
            run: dict[str, Any] = r.json()
            task = self.orchestrator.runs[run_id].task
            finished = run["state"] not in {"done", "failed", "cancelled"} or (task and task.done())
            if run["state"] in wanted and finished:
                return run
            assert time.monotonic() < deadline, f"run stuck in {run['state']}"
            time.sleep(0.02)

    def trace(self, run_id: str) -> dict[str, Any]:
        """The trace as M13 stored it (call after `wait`, when the run task has ended)."""
        store: TraceStore = m13_app.dependency_overrides[get_store]()
        return {
            "run": store.get_run(run_id),
            "steps": [s.model_dump() for s in store.read_steps(run_id)],
        }


def _asgi(app: FastAPI, name: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://{name}")


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    # A file database, not one shared in-memory connection: M13 receives trace steps of
    # parallel agents on several threads at once, as it does with Postgres in production.
    engine = create_engine(
        f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)  # includes traces_index, as M2's migration does
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def m2_session() -> Iterator[Session]:
        with factory() as session:
            yield session

    redis = fakeredis.FakeRedis()
    m2_app.dependency_overrides[m2_deps.get_session] = m2_session
    m2_app.dependency_overrides[m2_deps.get_redis] = lambda: redis
    store = TraceStore(engine, tmp_path / "traces")
    m13_app.dependency_overrides[get_store] = lambda: store

    services = HttpServices(_asgi(m2_app, "m2"), _asgi(m11_app, "m11"), _asgi(m13_app, "m13"))
    orchestrator = Orchestrator(
        services,
        stub_agents(),
        OrchestratorSettings(
            limits=LIMITS,
            policy=RetryPolicy(timeout_s=1.0, retries=2, backoff_s=0.0),
            approval_timeout_s=10,
        ),
    )
    m3_app.dependency_overrides[get_orchestrator] = lambda: orchestrator

    with TestClient(m2_app) as m2, TestClient(m3_app) as m3:
        creds = {"email": "student@uni.edu", "password": "correct-horse"}
        user_id = m2.post("/auth/register", json=creds).json()["user_id"]
        r = m2.put(f"/profiles/{user_id}", json={**PROFILE, "user_id": user_id})
        assert r.status_code == 200, r.text
        r = m2.post("/ideas", json={**IDEA, "user_id": user_id})
        assert r.status_code == 201, r.text
        yield World(m2, m3, orchestrator, user_id, r.json()["id"])

    for app in (m2_app, m3_app, m13_app):
        app.dependency_overrides.clear()
