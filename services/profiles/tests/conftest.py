from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import fakeredis
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("JWT_SECRET", "test-secret-at-least-16-chars")

from profile_service.dependencies import get_redis, get_session  # noqa: E402
from profile_service.main import app  # noqa: E402
from profile_service.models import Base  # noqa: E402


@pytest.fixture
def client() -> Iterator[TestClient]:
    """App wired to a fresh in-memory SQLite database and an in-memory Redis."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    redis = fakeredis.FakeRedis()

    def session_override() -> Iterator[Session]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[get_redis] = lambda: redis
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def register(client: TestClient, email: str = "student@uni.edu") -> str:
    resp = client.post("/auth/register", json={"email": email, "password": "correct-horse"})
    assert resp.status_code == 201, resp.text
    user_id: str = resp.json()["user_id"]
    return user_id


def profile_body(user_id: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "user_id": user_id,
        "skills": ["python", "react"],
        "hours_per_week": 10,
        "weeks_available": 12,
        "team_size": 2,
        "compute": "laptop",
        "goal": "portfolio",
        "interests": ["education"],
    }
    body.update(overrides)
    return body


def verdict_body(idea_id: str, version: int = 1) -> dict[str, Any]:
    dims = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]
    return {
        "idea_id": idea_id,
        "version": version,
        "run_id": "run_1",
        "verdict": "GO",
        "stability": "STABLE",
        "score": 74.0,
        "confidence": 0.8,
        "gates": {"evidence": "pass", "feasibility": "pass", "risk": "pass", "duplicate": "pass"},
        "weights": dict.fromkeys(dims, 100 / 6),
        "thresholds": {"T_go": 70, "T_no": 50, "floor": 1.5},
        "scores": [
            {
                "dimension": d,
                "score": 3.7,
                "confidence": 0.8,
                "evidence_ids": ["card_a1#c0"],
                "rubric_version": f"{d}@v1",
                "model": "test",
            }
            for d in dims
        ],
        "sensitivity": {"runs": 14, "flipped": 0},
        "versions": {"engine": "m11@v1", "rubrics": "r1", "profile_weights": "w1"},
    }
