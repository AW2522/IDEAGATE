"""Contract tests: the gateway talks to the real M2 app in-process (SQLite + fake Redis).

This checks that the gateway and the profile service agree on paths and payloads,
without starting any server.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("JWT_SECRET", "test-secret-at-least-16-chars")
os.environ["AUTH_RATE_LIMIT_PER_MINUTE"] = "5"
os.environ["RATE_LIMIT_PER_MINUTE"] = "1000"

from gateway_api import ratelimit  # noqa: E402
from gateway_api.main import app as gateway_app  # noqa: E402
from gateway_api.upstream import profiles_client  # noqa: E402
from profile_service import dependencies as m2_deps  # noqa: E402
from profile_service.main import app as m2_app  # noqa: E402
from profile_service.models import Base  # noqa: E402


@pytest.fixture
def client() -> Iterator[TestClient]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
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

    gateway_redis = fakeredis.FakeRedis()
    gateway_app.dependency_overrides[profiles_client] = in_process_m2
    gateway_app.dependency_overrides[ratelimit.get_redis] = lambda: gateway_redis

    with TestClient(gateway_app) as c:
        yield c

    gateway_app.dependency_overrides.clear()
    m2_app.dependency_overrides.clear()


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
