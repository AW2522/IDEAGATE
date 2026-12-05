"""M13 replay: a stored run's decision re-computed by the real M11 from the recorded request."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx

from orchestrator_service.replay import Replay, compare, recorded_decisions, replay
from verdict_engine.main import app as m11_app

from .conftest import World


def m11() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=m11_app), base_url="http://m11")


async def replay_with_m11(trace: dict[str, Any]) -> list[Replay]:
    async with m11() as client:
        return await replay(trace, client)


def test_a_finished_validate_replays_to_the_same_decision(world: World) -> None:
    run = world.wait(world.start_validate(use_cache=False)["run_id"])
    trace = world.trace(run["run_id"])

    steps = recorded_decisions(trace)
    assert [s["tool"] for s in steps] == ["m11.verdict"]
    request = json.loads(steps[0]["input"])
    assert len(request["scores"]) == 6  # every agent result is in the recorded request

    results = asyncio.run(replay_with_m11(trace))
    assert [r.same for r in results] == [True]


def test_a_changed_decision_is_reported(world: World) -> None:
    run = world.wait(world.start_validate(use_cache=False)["run_id"])
    trace = world.trace(run["run_id"])
    step = recorded_decisions(trace)[0]
    recorded = json.loads(step["output"])
    recorded["score"] = recorded["score"] + 7.5  # as if the rules had changed since
    step["output"] = json.dumps(recorded)

    (result,) = asyncio.run(replay_with_m11(trace))
    assert not result.same
    assert set(result.differences) == {"score"}


def test_a_cache_hit_has_nothing_to_replay(world: World) -> None:
    world.wait(world.start_validate()["run_id"])
    cached = world.wait(world.start_validate()["run_id"])
    assert cached["result"]["cached"] is True
    assert recorded_decisions(world.trace(cached["run_id"])) == []


def test_compare_ignores_fields_outside_the_decision() -> None:
    old = {"verdict": "GO", "score": 71.0, "run_id": "run_a"}
    new = {"verdict": "GO", "score": 71.0, "run_id": "run_b"}
    assert compare(old, new) == {}
    assert compare(old, {**new, "verdict": "PIVOT"}) == {
        "verdict": {"recorded": "GO", "replayed": "PIVOT"}
    }
