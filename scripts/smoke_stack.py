"""End-to-end smoke test through the UI's nginx, exactly as a browser uses the system.

Usage:  python scripts/smoke_stack.py http://localhost:8080
Path: browser -> ui (nginx) -> /api -> gateway (M1) -> profiles (M2) -> Postgres/Redis,
and for runs: gateway -> orchestrator (M3) -> M2, verdict engine (M11), traces (M13).
"""

from __future__ import annotations

import io
import json
import os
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


def call(
    url: str, method: str = "GET", body: Any = None, token: str | None = None
) -> tuple[int, Any]:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
            ctype = resp.headers.get("content-type", "")
            return resp.status, json.loads(raw) if "json" in ctype else raw.decode()
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"null")


def expect(label: str, ok: bool, got: object) -> None:
    print(f"{'ok' if ok else 'FAILED':6} {label}: {got}")
    if not ok:
        raise SystemExit(1)


def wait_ready(base: str, seconds: int = 90) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            if call(f"{base}/api/ready")[0] == 200:
                return
        except OSError:
            pass
        if time.monotonic() > deadline:
            raise TimeoutError("stack not ready")
        time.sleep(2)


def wait_run(api: str, run_id: str, token: str, *states: str) -> Any:
    wanted = set(states) | {"done", "failed", "cancelled", "needs_approval"}
    deadline = time.monotonic() + 900  # Discover: debate + one Validate per idea
    while True:
        code, run = call(f"{api}/runs/{run_id}", token=token)
        if code == 200 and run["state"] in wanted:
            return run
        if time.monotonic() > deadline:
            raise TimeoutError(f"run {run_id} stuck: {run}")
        time.sleep(0.5)


def main(base: str) -> None:
    """Each check exits with status 1 on failure (expect), so reaching the end means passed."""
    wait_ready(base)
    if isinstance(sys.stdout, io.TextIOWrapper):  # titles may hold characters cp1252 lacks
        sys.stdout.reconfigure(errors="replace")
    api = f"{base}/api"

    code, html = call(f"{base}/")
    expect("UI page served", code == 200 and '<div id="root">' in html, code)
    expect("nginx health", call(f"{base}/healthz")[0] == 200, "ok")

    code, _ = call(f"{api}/profile")
    expect("profile without login is refused", code == 401, code)

    creds = {"email": f"e2e-{uuid.uuid4().hex[:8]}@example.com", "password": "e2e-password"}
    code, _ = call(f"{api}/auth/register", "POST", creds)
    expect("register via gateway", code == 201, code)
    code, body = call(f"{api}/auth/login", "POST", creds)
    expect("login via gateway", code == 200, code)
    token = body["access_token"]

    profile = {
        "skills": ["python"],
        "hours_per_week": 10,
        "weeks_available": 12,
        "team_size": 2,
        "goal": "portfolio",
        "interests": ["education"],
    }
    code, body = call(f"{api}/profile", "PUT", profile, token)
    expect("save profile", code == 200, f"version {body.get('version')}")
    code, body = call(f"{api}/profile", token=token)
    expect("read profile back", code == 200 and body["profile"]["team_size"] == 2, code)

    idea = {"title": "E2E idea", "text": "An idea created by the end-to-end smoke test."}
    code, body = call(f"{api}/ideas", "POST", idea, token)
    expect("create idea", code == 201, body.get("id"))
    code, body = call(f"{api}/ideas", token=token)
    expect("list ideas", code == 200 and len(body) == 1, f"{len(body)} idea(s)")
    idea_id = body[0]["id"]

    # M3 + M11 + M13: a Validate run that first stops at a small budget for approval.
    start = {"idea_id": idea_id, "version": 1, "budget": {"max_tokens": 500}}
    code, run = call(f"{api}/runs/validate", "POST", start, token)
    expect("start validate run", code == 202, run.get("run_id"))
    run = wait_run(api, run["run_id"], token, "needs_approval")
    expect("run stops at budget", run["state"] == "needs_approval", run["pause_reason"])
    code, _ = call(f"{api}/runs/{run['run_id']}/approval", "POST", {"approve": True}, token)
    expect("approve more budget", code == 200, code)
    run = wait_run(api, run["run_id"], token)
    for _ in range(3):  # real model calls may use more than estimated: approve each pause
        if run["state"] != "needs_approval":
            break
        call(f"{api}/runs/{run['run_id']}/approval", "POST", {"approve": True}, token)
        run = wait_run(api, run["run_id"], token)
    verdict = (run.get("result") or {}).get("verdict", {})
    expect("run finished with a verdict", run["state"] == "done", verdict.get("verdict"))
    code, body = call(f"{api}/ideas/{idea_id}/versions/1/verdict", token=token)
    expect("verdict saved", code == 200 and body["run_id"] == run["run_id"], code)
    code, trace = call(f"{api}/runs/{run['run_id']}/trace", token=token)
    expect("trace stored", code == 200 and len(trace["steps"]) > 10, f"{len(trace['steps'])} steps")

    if os.environ.get("SMOKE_SKIP_DISCOVER") == "1":
        # CI: a Discover run makes ~50 model calls; the free tier's daily quota is shared.
        print("skip   discover run (SMOKE_SKIP_DISCOVER=1)")
        print("END-TO-END SMOKE TEST PASSED")
        return

    # M3 + M4 + M5: a Discover run; the scouts query the public sources through M5.
    code, run = call(f"{api}/runs/discover", "POST", {}, token)
    expect("start discover run", code == 202, run.get("run_id"))
    run = wait_run(api, run["run_id"], token)
    ideas = (run.get("result") or {}).get("ideas", [])
    expect("discover finished with ideas", run["state"] == "done" and ideas, f"{len(ideas)} ideas")
    ranked = [f"{i.get('verdict')} {i.get('score')}: {i['title']}" for i in ideas]
    expect("ideas validated and ranked", all(i.get("verdict") for i in ideas), ranked)
    code, trace = call(f"{api}/runs/{run['run_id']}/trace", token=token)
    scouts = [s for s in trace["steps"] if str(s.get("tool") or "").startswith("scout.")]
    expect("scouts ran", code == 200 and len(scouts) == 3, [s.get("output") for s in scouts])

    print("END-TO-END SMOKE TEST PASSED")


if __name__ == "__main__":
    main(local_base(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"))
