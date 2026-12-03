"""Smoke test for a running Verdict Engine (M11). Standard library only.

Usage:  python scripts/smoke_verdict.py http://localhost:8000
Exits non-zero on the first failure, so CI/Jenkins can use it as a gate.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.parse
import urllib.request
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


# Worked example from Project Description 5.4: expected score 70.5, GO, BORDERLINE.
WORKED_EXAMPLE = {
    "demand_pain": 3.5,
    "competition": 2.0,
    "differentiation": 3.0,
    "feasibility": 4.0,
    "risk": 3.5,
    "learning": 4.5,
}


def call(base: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        base + path, data=data, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        result: dict[str, Any] = json.load(resp)
        return result


def wait_ready(base: str, seconds: int = 30) -> None:
    deadline = time.monotonic() + seconds
    while True:
        try:
            call(base, "/ready")
            return
        except OSError:
            if time.monotonic() > deadline:
                raise
            time.sleep(1)


def main(base: str) -> int:
    wait_ready(base)
    assert call(base, "/health") == {"status": "ok"}, "health failed"

    request = {
        "idea_id": "idea_smoke",
        "run_id": "run_smoke",
        "profile": {
            "user_id": "u_smoke",
            "hours_per_week": 10,
            "weeks_available": 12,
            "team_size": 2,
            "goal": "portfolio",
        },
        "scores": [
            {
                "dimension": dim,
                "score": value,
                "confidence": 0.6 if dim == "competition" else 0.8,
                "evidence_ids": ["card_smoke#c0"],
                "rubric_version": f"{dim}@v1",
                "model": "smoke",
            }
            for dim, value in WORKED_EXAMPLE.items()
        ],
        "n_sources": 5,
        "n_platforms": 3,
        "estimated_hours": 100,
    }
    v = call(base, "/verdict", request)
    print(f"verdict={v['verdict']} stability={v['stability']} score={v['score']}")
    for flip in v["sensitivity"]["flips"]:
        print(f"  flips: {flip}")
    for change in v["what_would_make_go"]:
        print(f"  what-if: {change['change']} -> {change['new_verdict']} {change['new_score']}")
    assert (v["verdict"], v["stability"], v["score"]) == ("GO", "BORDERLINE", 70.5), v

    v2 = call(base, "/whatif", {"base": request, "score_changes": {"competition": 3.0}})
    print(f"what-if v{v2['version']}: {v2['verdict']} {v2['stability']} {v2['score']}")
    assert (v2["version"], v2["verdict"], v2["score"]) == (2, "GO", 73.5), v2

    print("SMOKE TEST PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main(local_base(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000")))
