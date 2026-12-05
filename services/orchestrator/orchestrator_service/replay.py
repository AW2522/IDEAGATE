"""M13 replay: re-run a stored run's decision from its recorded tool results.

    python -m orchestrator_service.replay run_0123456789ab

Run it in the orchestrator pod (`kubectl exec deploy/orchestrator -- python -m ...`) or
locally with TRACES_URL and VERDICT_URL set. No agent and no model is called again: the
verdict step of every run records the exact request it sent to M11, which holds every agent
result (scores with their evidence ids, source counts, hours, accepted objections). Replay
sends that request to M11 again and compares the answer with the recorded one, so a changed
rule, weight or engine version shows up as a difference. Exit code 0: same decision,
1: a difference, 2: the run has no recorded decision (a cache hit, or older than replay).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

DECISION_TOOLS = {"m11.verdict": "/verdict", "m11.whatif": "/whatif"}
COMPARED = ("verdict", "stability", "score", "confidence", "gates", "weakest_dimension")
RUN_ID = re.compile(r"^run_[a-f0-9]{12}$")


@dataclass
class Replay:
    step_id: int
    tool: str
    differences: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def same(self) -> bool:
        return not self.differences


def recorded_decisions(trace: dict[str, Any]) -> list[dict[str, Any]]:
    """The M11 calls of a run that recorded their input and output."""
    return [
        s
        for s in trace["steps"]
        if s["kind"] == "tool_call"
        and s.get("tool") in DECISION_TOOLS
        and s.get("input")
        and s.get("output")
    ]


def compare(recorded: dict[str, Any], replayed: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for key in COMPARED:
        old, new = recorded.get(key), replayed.get(key)
        if isinstance(old, float) and isinstance(new, float):
            if abs(old - new) > 1e-9:
                out[key] = {"recorded": old, "replayed": new}
        elif old != new:
            out[key] = {"recorded": old, "replayed": new}
    return out


async def replay(trace: dict[str, Any], m11: httpx.AsyncClient) -> list[Replay]:
    results = []
    for step in recorded_decisions(trace):
        resp = await m11.post(
            DECISION_TOOLS[step["tool"]],
            content=step["input"],
            headers={"content-type": "application/json"},
        )
        resp.raise_for_status()
        diffs = compare(json.loads(step["output"]), resp.json())
        results.append(Replay(step["step_id"], step["tool"], diffs))
    return results


async def _main(run_id: str, traces_url: str, verdict_url: str) -> int:
    async with httpx.AsyncClient(base_url=traces_url, timeout=30) as m13:
        resp = await m13.get(f"/runs/{run_id}/trace")
        resp.raise_for_status()
        trace = resp.json()
    async with httpx.AsyncClient(base_url=verdict_url, timeout=30) as m11:
        results = await replay(trace, m11)
    report = {
        "run_id": run_id,
        "workflow": trace["run"]["workflow"],
        "replayed": [
            {"step_id": r.step_id, "tool": r.tool, "same": r.same, "differences": r.differences}
            for r in results
        ],
    }
    print(json.dumps(report, indent=2))
    if not results:
        return 2
    return 0 if all(r.same for r in results) else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="orchestrator_service.replay", description=__doc__)
    parser.add_argument("run_id")
    args = parser.parse_args(argv)
    if not RUN_ID.fullmatch(args.run_id):
        parser.error("run id must look like run_0123456789ab")
    traces_url = os.environ.get("TRACES_URL", "http://traces:8000")
    verdict_url = os.environ.get("VERDICT_URL", "http://verdict:8000")
    return asyncio.run(_main(args.run_id, traces_url, verdict_url))


if __name__ == "__main__":
    sys.exit(main())
