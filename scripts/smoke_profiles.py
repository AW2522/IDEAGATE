"""Smoke test for a running Profile service (M2) with real Postgres and Redis.

Usage:  python scripts/smoke_profiles.py http://localhost:8002
Walks one user journey: register, login, profile, idea, version, verdict, cache.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

# Smoke tests only ever target this machine (compose ports or a kubectl port-forward).
# The URL is rebuilt from fixed host names and a number, so no other address is reachable.
LOCAL_HOSTS = {"localhost": "http://localhost", "127.0.0.1": "http://127.0.0.1"}


def local_base(arg: str) -> str:
    parsed = urllib.parse.urlsplit(arg)
    origin = LOCAL_HOSTS.get(parsed.hostname or "")
    if parsed.scheme != "http" or origin is None or parsed.port is None:
        raise SystemExit(
            f"expected http://localhost:<port> or http://127.0.0.1:<port>, got {arg!r}"
        )
    return f"{origin}:{int(parsed.port)}"


def call(base: str, method: str, path: str, body: Any = None) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        base + path, data=data, method=method, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"null")


def wait_ready(base: str, seconds: int = 60) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            if call(base, "GET", "/ready")[0] == 200:
                return
        except OSError:
            pass
        if time.monotonic() > deadline:
            raise TimeoutError("service not ready")
        time.sleep(1)


def expect(label: str, got: int, want: int) -> None:
    status = "ok" if got == want else "FAILED"
    print(f"{status:6} {label}: {got}")
    if got != want:
        raise SystemExit(1)


def main(base: str) -> int:
    wait_ready(base)
    email = f"smoke-{uuid.uuid4().hex[:8]}@example.com"
    creds = {"email": email, "password": "smoke-password"}

    code, body = call(base, "POST", "/auth/register", creds)
    expect("register", code, 201)
    user_id = body["user_id"]
    expect("duplicate register", call(base, "POST", "/auth/register", creds)[0], 409)
    expect("login", call(base, "POST", "/auth/login", creds)[0], 200)
    wrong = {**creds, "password": "wrong-password"}
    expect("wrong password", call(base, "POST", "/auth/login", wrong)[0], 401)

    profile = {
        "user_id": user_id,
        "skills": ["python"],
        "hours_per_week": 10,
        "weeks_available": 12,
        "team_size": 2,
        "goal": "portfolio",
    }
    code, body = call(base, "PUT", f"/profiles/{user_id}", profile)
    expect("save profile (v1)", code, 200)
    code, body = call(base, "PUT", f"/profiles/{user_id}", {**profile, "team_size": 1})
    expect(f"change profile (v{body['version']})", body["version"], 2)

    idea = {"user_id": user_id, "title": "Smoke idea", "text": "An idea created by the smoke test."}
    code, body = call(base, "POST", "/ideas", idea)
    expect("create idea", code, 201)
    idea_id = body["id"]
    code, _ = call(
        base,
        "POST",
        f"/ideas/{idea_id}/versions",
        {"user_id": user_id, "text": "Version two of the smoke idea."},
    )
    expect("add version 2", code, 201)

    dims = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]
    verdict = {
        "idea_id": idea_id,
        "version": 2,
        "run_id": "run_smoke",
        "verdict": "PIVOT",
        "stability": "STABLE",
        "score": 61.0,
        "confidence": 0.7,
        "gates": dict.fromkeys(["evidence", "feasibility", "risk", "duplicate"], "pass"),
        "weights": dict.fromkeys(dims, 100 / 6),
        "thresholds": {"T_go": 70, "T_no": 50, "floor": 1.5},
        "scores": [
            {
                "dimension": d,
                "score": 3.05,
                "confidence": 0.7,
                "evidence_ids": ["card_smoke#c0"],
                "rubric_version": f"{d}@v1",
                "model": "smoke",
            }
            for d in dims
        ],
        "sensitivity": {"runs": 14, "flipped": 0},
        "versions": {"engine": "m11@v1", "rubrics": "r1", "profile_weights": "w1"},
    }
    expect("store verdict (JSONB)", call(base, "POST", "/verdicts", verdict)[0], 201)
    code, body = call(base, "GET", f"/ideas/{idea_id}/versions?user_id={user_id}")
    expect(f"history shows verdict {body[1]['verdict']}", code, 200)

    key = {
        "idea_id": idea_id,
        "version": 2,
        "profile_version": 2,
        "rubrics_version": "r1",
        "weights_version": "w1",
        "engine_version": "m11@v1",
    }
    expect("cache miss", int(call(base, "POST", "/cache/verdict/lookup", key)[1]["hit"]), 0)
    store = {"key": key, "verdict": verdict}
    expect("cache store", call(base, "PUT", "/cache/verdict", store)[0], 204)
    expect("cache hit", int(call(base, "POST", "/cache/verdict/lookup", key)[1]["hit"]), 1)

    print("SMOKE TEST PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main(local_base(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8002")))
