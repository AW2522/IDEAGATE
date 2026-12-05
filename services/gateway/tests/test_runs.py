"""Contract tests for the run routes: gateway -> M3 -> (M2, M11, M13), all in-process."""

from __future__ import annotations

import time
from typing import Any

from fastapi.testclient import TestClient

from .conftest import PROFILE, signup


def setup_idea(client: TestClient, email: str = "runner@uni.edu") -> tuple[dict[str, str], str]:
    headers = signup(client, email)
    assert client.put("/profile", json=PROFILE, headers=headers).status_code == 200
    idea = {"title": "Lab booking app", "text": "Let students book shared lab equipment."}
    r = client.post("/ideas", json=idea, headers=headers)
    assert r.status_code == 201
    return headers, r.json()["id"]


def wait(client: TestClient, run_id: str, headers: dict[str, str], *states: str) -> Any:
    wanted = set(states) | {"done", "failed", "cancelled"}
    deadline = time.monotonic() + 15
    while True:
        run = client.get(f"/runs/{run_id}", headers=headers).json()
        if run["state"] in wanted:
            return run
        assert time.monotonic() < deadline, run["state"]
        time.sleep(0.02)


def test_validate_through_the_gateway_and_read_the_trace(client: TestClient) -> None:
    headers, idea_id = setup_idea(client)
    r = client.post("/runs/validate", json={"idea_id": idea_id, "version": 1}, headers=headers)
    assert r.status_code == 202, r.text
    run = wait(client, r.json()["run_id"], headers)
    assert run["state"] == "done", run["error"]

    # The verdict is now visible through the existing idea route too.
    verdict = client.get(f"/ideas/{idea_id}/versions/1/verdict", headers=headers)
    assert verdict.status_code == 200
    assert verdict.json()["run_id"] == run["run_id"]

    deadline = time.monotonic() + 5
    while True:  # M3 writes the final status right after the state turns "done"
        trace = client.get(f"/runs/{run['run_id']}/trace", headers=headers)
        assert trace.status_code == 200
        if trace.json()["run"]["status"] == "done" or time.monotonic() > deadline:
            break
        time.sleep(0.02)
    body = trace.json()
    assert body["run"]["status"] == "done"
    assert any(s["agent"] == "retriever" for s in body["steps"])

    with client.stream("GET", f"/runs/{run['run_id']}/events", headers=headers) as stream:
        assert stream.status_code == 200
        text = "".join(stream.iter_text())
    assert "event: state" in text
    assert '"state": "done"' in text


def test_runs_and_traces_are_private(client: TestClient) -> None:
    headers, idea_id = setup_idea(client)
    run = client.post("/runs/validate", json={"idea_id": idea_id, "version": 1}, headers=headers)
    run_id = run.json()["run_id"]
    other = signup(client, "other@uni.edu")
    assert client.get(f"/runs/{run_id}", headers=other).status_code == 404
    assert client.get(f"/runs/{run_id}/trace", headers=other).status_code == 404
    assert client.get(f"/runs/{run_id}/events", headers=other).status_code == 404
    # Someone else's idea cannot be validated either.
    r = client.post("/runs/validate", json={"idea_id": idea_id, "version": 1}, headers=other)
    assert r.status_code == 404
    wait(client, run_id, headers)


def test_budget_approval_through_the_gateway(client: TestClient) -> None:
    headers, idea_id = setup_idea(client)
    body = {"idea_id": idea_id, "version": 1, "budget": {"max_tokens": 500}}
    run_id = client.post("/runs/validate", json=body, headers=headers).json()["run_id"]
    assert wait(client, run_id, headers, "needs_approval")["state"] == "needs_approval"
    r = client.post(f"/runs/{run_id}/approval", json={"approve": True}, headers=headers)
    assert r.status_code == 200
    assert wait(client, run_id, headers)["state"] == "done"


def test_whatif_and_discover_through_the_gateway(client: TestClient) -> None:
    headers, idea_id = setup_idea(client)
    body = {"idea_id": idea_id, "version": 1}
    base = client.post("/runs/validate", json=body, headers=headers).json()["run_id"]
    wait(client, base, headers)
    r = client.post(f"/runs/{base}/whatif", json={"estimated_hours": 20}, headers=headers)
    assert r.status_code == 202, r.text
    assert wait(client, r.json()["run_id"], headers)["state"] == "done"

    r = client.post("/runs/discover", json={}, headers=headers)
    assert r.status_code == 202
    assert len(wait(client, r.json()["run_id"], headers)["result"]["ideas"]) >= 1


def test_run_input_is_validated_at_the_gateway(client: TestClient) -> None:
    headers, idea_id = setup_idea(client)
    bad = [
        {"idea_id": "../etc", "version": 1},
        {"idea_id": idea_id, "version": 0},
        {"idea_id": idea_id, "version": 1, "user_id": "someone_else"},  # never from the body
        {"idea_id": idea_id, "version": 1, "budget": {"max_tokens": -1}},
    ]
    for body in bad:
        assert client.post("/runs/validate", json=body, headers=headers).status_code == 422
    assert client.get("/runs/not_a_run", headers=headers).status_code == 422
    assert client.post("/runs/run_0123456789ab/whatif", json={}, headers=headers).status_code == 422
    assert client.get("/runs/run_0123456789ab", headers=headers).status_code == 404
    assert client.post("/runs/discover", json={}).status_code == 401


def test_clarify_goes_to_m3_with_the_token_user(client: TestClient) -> None:
    headers, _ = setup_idea(client, "clarify@uni.edu")
    body = {"text": "An assistant that recommends study groups to users."}
    r = client.post("/ideas/clarify", json=body, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json() == {"questions": []}  # no M9 in this in-process setup
    assert client.post("/ideas/clarify", json={"text": "short"}, headers=headers).status_code == 422
    assert client.post("/ideas/clarify", json=body).status_code == 401
