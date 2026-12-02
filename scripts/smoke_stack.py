"""End-to-end smoke test through the UI's nginx, exactly as a browser uses the system.

Usage:  python scripts/smoke_stack.py http://localhost:8080
Path: browser -> ui (nginx) -> /api -> gateway (M1) -> profiles (M2) -> Postgres/Redis.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any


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


def main(base: str) -> int:
    wait_ready(base)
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

    print("END-TO-END SMOKE TEST PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"))
