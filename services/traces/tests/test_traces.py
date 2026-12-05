"""M13 API tests: SQLite stands in for Postgres, a temporary folder for the volume."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from trace_service.main import app, get_store
from trace_service.store import TraceStore, check_run_id, metadata

RUN = "run_0123456789ab"


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    metadata.create_all(engine)
    store = TraceStore(engine, tmp_path / "traces")
    app.dependency_overrides[get_store] = lambda: store
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def step(step_id: int, **extra: Any) -> dict[str, Any]:
    return {
        "run_id": RUN,
        "step_id": step_id,
        "agent": "scorer.risk",
        "kind": "llm_call",
        "ts": datetime.now(UTC).isoformat(),
        **extra,
    }


def start(client: TestClient, user: str = "u_1") -> None:
    body = {"run_id": RUN, "user_id": user, "workflow": "validate"}
    assert client.post("/runs", json=body).status_code == 201


def test_steps_are_stored_in_order_and_cost_is_summed(client: TestClient, tmp_path: Path) -> None:
    start(client)
    # Steps may arrive out of order from parallel agents; the trace is sorted by step id.
    assert client.post(f"/runs/{RUN}/steps", json=step(1, cost_usd=0.02)).status_code == 204
    assert client.post(f"/runs/{RUN}/steps", json=step(0, cost_usd=0.01)).status_code == 204
    r = client.patch(f"/runs/{RUN}", json={"status": "done", "latency_ms": 1234})
    assert r.status_code == 200

    trace = client.get(f"/runs/{RUN}/trace", params={"user_id": "u_1"}).json()
    assert [s["step_id"] for s in trace["steps"]] == [0, 1]
    assert trace["run"]["status"] == "done"
    assert trace["run"]["latency_ms"] == 1234
    assert trace["run"]["cost_usd"] == pytest.approx(0.03)
    # JSON lines on disk: one line per step.
    lines = (tmp_path / "traces" / f"{RUN}.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2


def test_other_users_cannot_read_a_trace(client: TestClient) -> None:
    start(client, user="u_owner")
    assert client.get(f"/runs/{RUN}/trace", params={"user_id": "u_other"}).status_code == 404


def test_unknown_run_and_duplicates(client: TestClient) -> None:
    assert client.get(f"/runs/{RUN}/trace").status_code == 404
    assert client.post(f"/runs/{RUN}/steps", json=step(0)).status_code == 404
    start(client)
    body = {"run_id": RUN, "user_id": "u_1", "workflow": "validate"}
    assert client.post("/runs", json=body).status_code == 409


def test_step_must_belong_to_the_run_in_the_path(client: TestClient) -> None:
    start(client)
    other = {**step(0), "run_id": "run_ffffffffffff"}
    assert client.post(f"/runs/{RUN}/steps", json=other).status_code == 422


def test_bad_run_ids_are_rejected(client: TestClient) -> None:
    assert client.get("/runs/..%2F..%2Fetc/trace").status_code == 404
    assert client.get("/runs/run_XYZ/trace").status_code == 422
    with pytest.raises(ValueError):
        check_run_id("../secret")


def test_list_runs_of_a_user(client: TestClient) -> None:
    start(client)
    runs = client.get("/runs", params={"user_id": "u_1"}).json()
    assert [r["run_id"] for r in runs] == [RUN]
    assert client.get("/runs", params={"user_id": "u_2"}).json() == []


def test_health_and_ready(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}


def test_dashboard_sums_up_the_recent_runs(client: TestClient) -> None:
    start(client)
    steps = [
        step(0, agent="orchestrator", kind="decision", tool="m2.cache", output="cache miss"),
        step(1, agent="guard", kind="tool_call", output="allowed", latency_ms=40),
        step(2, latency_ms=900, model="scorer-lora@v1", cost_usd=0.0),
        step(3, agent="scorer.demand_pain", latency_ms=1500, model="gpt-oss-20b", cost_usd=0.004),
        step(4, agent="scorer.learning", error="timeout after 30s", latency_ms=30000),
        step(5, agent="scorer.learning", retries=1, latency_ms=700, model="gpt-oss-20b"),
        step(6, agent="orchestrator", kind="decision", output="needs_approval: steps 12 > 10"),
        step(7, agent="orchestrator", kind="decision", output="scoring: user approved one more"),
    ]
    for s in steps:
        assert client.post(f"/runs/{RUN}/steps", json=s).status_code == 204
    client.patch(f"/runs/{RUN}", json={"status": "done", "latency_ms": 5000})

    d = client.get("/dashboard").json()
    assert d["runs"] == 1
    assert d["runs_by_workflow_and_status"] == {"validate:done": 1}
    assert d["cost_per_verdict_usd"] == pytest.approx(0.004)
    assert d["cache_hit_rate"] == 0.0
    assert d["latency_ms_per_agent"]["scorer.learning"]["calls"] == 2
    assert "orchestrator" not in d["latency_ms_per_agent"]
    assert d["fallbacks"] == {
        "failed_attempts": 1,
        "recovered_by_retry": 1,
        "scores_from_fine_tuned_model": 1,
        "scores_from_hosted_model": 2,
        "hosted_share": 0.667,
    }
    assert d["approvals"] == {"asked": 1, "approved": 1, "declined": 0}
    assert d["blocked_injections"] == 0

    page = client.get("/dashboard.html")
    assert page.status_code == 200
    assert "scorer.learning" in page.text and "<script" not in page.text


def test_dashboard_counts_blocked_input_and_is_empty_without_runs(client: TestClient) -> None:
    empty = client.get("/dashboard").json()
    assert empty["runs"] == 0 and empty["cost_per_verdict_usd"] is None
    start(client)
    blocked = step(0, agent="guard", kind="tool_call", output="blocked: prompt injection")
    client.post(f"/runs/{RUN}/steps", json=blocked)
    assert client.get("/dashboard").json()["blocked_injections"] == 1
