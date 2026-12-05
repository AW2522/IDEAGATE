"""Whole runs through the M3 API, with the real M2, M11 and M13 behind it."""

from __future__ import annotations

from typing import Any

from ideagate_common.schemas import DimensionScore
from orchestrator_service.agents import AgentOutput, StubRetriever, StubScorer, ValidateContext

from .conftest import World


def agents_in(trace: dict[str, Any]) -> list[str]:
    return [s["agent"] for s in trace["steps"] if s["kind"] != "decision"]


# --------------------------------------------------------------------- Validate


def test_validate_runs_every_step_and_saves_the_verdict(world: World) -> None:
    run = world.start_validate()
    assert run["state"] in {"created", "checking_cache", "retrieving", "scoring"}
    run = world.wait(run["run_id"])
    assert run["state"] == "done", run["error"]

    verdict = run["result"]["verdict"]
    assert verdict["verdict"] in {"GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"}
    assert verdict["run_id"] == run["run_id"]
    assert verdict["versions"]["rubrics"] == "stub-r0"  # stub output is always labelled

    # M2 stored it: the gateway's GET .../verdict will find it.
    saved = world.m2.get(
        f"/ideas/{world.idea_id}/versions/1/verdict", params={"user_id": world.user_id}
    )
    assert saved.status_code == 200
    assert saved.json()["run_id"] == run["run_id"]

    trace = world.trace(run["run_id"])
    assert trace["run"]["status"] == "done"
    assert trace["run"]["user_id"] == world.user_id
    called = agents_in(trace)
    assert called[:2] == ["guard", "retriever"]  # M12 input rail runs first
    assert sorted(a for a in called if a.startswith("scorer.")) == sorted(
        f"scorer.{d}"
        for d in (
            "demand_pain",
            "competition",
            "differentiation",
            "feasibility",
            "risk",
            "learning",
        )
    )
    assert {"estimator", "critic", "orchestrator"} <= set(called)
    # Every decision is traced: one record per state transition.
    decisions = [s["output"].split(":")[0] for s in trace["steps"] if s["kind"] == "decision"]
    for state in ("checking_cache", "retrieving", "scoring", "critiquing", "deciding", "done"):
        assert state in decisions
    assert [s["step_id"] for s in trace["steps"]] == list(range(len(trace["steps"])))


def test_second_validate_is_a_cache_hit_and_runs_no_agents(world: World) -> None:
    first = world.wait(world.start_validate()["run_id"])
    second = world.wait(world.start_validate()["run_id"])
    assert second["state"] == "done"
    assert second["result"]["cached"] is True
    assert second["result"]["verdict"]["score"] == first["result"]["verdict"]["score"]
    trace = world.trace(second["run_id"])
    assert agents_in(trace) == []
    assert any(s["cache_hit"] for s in trace["steps"])


def test_use_cache_false_runs_again(world: World) -> None:
    world.wait(world.start_validate()["run_id"])
    again = world.wait(world.start_validate(use_cache=False)["run_id"])
    assert again["result"]["cached"] is False
    assert "retriever" in agents_in(world.trace(again["run_id"]))


def test_a_failing_scorer_abstains_and_the_run_still_finishes(world: World) -> None:
    class BrokenScorer(StubScorer):
        async def run(self, ctx: ValidateContext) -> AgentOutput[DimensionScore]:
            raise RuntimeError("model overloaded")

    scorers = world.orchestrator.agents.scorers
    scorers[0] = BrokenScorer(scorers[0].dimension)  # type: ignore[attr-defined]
    run = world.wait(world.start_validate()["run_id"])
    assert run["state"] == "done"
    abstained = [s for s in run["result"]["verdict"]["scores"] if s["abstained"]]
    assert [s["dimension"] for s in abstained] == ["demand_pain"]
    attempts = [
        s for s in world.trace(run["run_id"])["steps"] if s["agent"] == "scorer.demand_pain"
    ]
    assert [s["retries"] for s in attempts] == [0, 1, 2]  # first try + 2 retries, all traced


def test_a_retriever_that_times_out_fails_the_run(world: World) -> None:
    class SlowRetriever(StubRetriever):
        async def run(self, ctx: ValidateContext) -> AgentOutput[Any]:
            import asyncio

            await asyncio.sleep(5)
            raise AssertionError("not reached")

    world.orchestrator.agents.retriever = SlowRetriever()
    run = world.wait(world.start_validate()["run_id"])
    assert run["state"] == "failed"
    assert "timeout" in run["error"]
    assert world.trace(run["run_id"])["run"]["status"] == "failed"


def test_the_input_rail_blocks_before_any_agent_runs(world: World) -> None:
    from ideagate_common.schemas import ScreenResponse
    from orchestrator_service.agents import StubGuard

    class BlockingGuard(StubGuard):
        async def run(self, ctx: ValidateContext) -> AgentOutput[Any]:
            return AgentOutput(ScreenResponse(allowed=False, text="", reasons=["injection"]))

    world.orchestrator.agents.guard = BlockingGuard()
    run = world.wait(world.start_validate()["run_id"])
    assert run["state"] == "failed"
    assert run["error"] == "input blocked: injection"
    called = agents_in(world.trace(run["run_id"]))
    assert "guard" in called
    assert "retriever" not in called


# ------------------------------------------------------------------ budget stop


def test_run_stops_at_budget_and_continues_after_approval(world: World) -> None:
    run = world.start_validate(budget={"max_tokens": 1000})
    run = world.wait(run["run_id"], "needs_approval")
    assert run["state"] == "needs_approval"
    assert run["paused_step"] == "scoring"  # retrieval used no tokens; scoring would
    assert run["pause_reason"].startswith("tokens")
    assert world.trace(run["run_id"])["run"]["status"] == "needs_approval"

    body = {"user_id": world.user_id, "approve": True}
    assert world.m3.post(f"/runs/{run['run_id']}/approval", json=body).status_code == 200
    run = world.wait(run["run_id"])
    assert run["state"] == "done"
    assert run["budget"]["used"]["tokens"] > 1000


def test_rejecting_the_approval_cancels_the_run(world: World) -> None:
    run = world.wait(world.start_validate(budget={"max_tokens": 1000})["run_id"], "needs_approval")
    body = {"user_id": world.user_id, "approve": False}
    world.m3.post(f"/runs/{run['run_id']}/approval", json=body)
    run = world.wait(run["run_id"])
    assert run["state"] == "cancelled"
    # No scorer ran: the stop happened before the expensive step.
    assert not any(a.startswith("scorer.") for a in agents_in(world.trace(run["run_id"])))


def test_approval_is_refused_when_nothing_waits(world: World) -> None:
    run = world.wait(world.start_validate()["run_id"])
    body = {"user_id": world.user_id, "approve": True}
    assert world.m3.post(f"/runs/{run['run_id']}/approval", json=body).status_code == 409


def test_a_user_cannot_raise_the_budget(world: World) -> None:
    run = world.start_validate(budget={"max_tokens": 10**9})
    assert run["budget"]["limits"]["tokens"] == 20000


# ------------------------------------------------------------- re-run only changes


def test_whatif_reruns_only_the_verdict(world: World) -> None:
    base = world.wait(world.start_validate()["run_id"])
    body = {"user_id": world.user_id, "score_changes": {"demand_pain": 5.0, "competition": 5.0}}
    r = world.m3.post(f"/runs/{base['run_id']}/whatif", json=body)
    assert r.status_code == 202, r.text
    run = world.wait(r.json()["run_id"])
    assert run["state"] == "done"
    assert run["result"]["base_run_id"] == base["run_id"]
    tools = [s["tool"] for s in world.trace(run["run_id"])["steps"] if s["kind"] != "decision"]
    assert tools == ["m11.whatif"]  # no agent ran again


def test_challenge_reruns_critic_and_verdict_only(world: World) -> None:
    base = world.wait(world.start_validate(use_cache=False)["run_id"])
    evidence_id = base["result"]["verdict"]["scores"][0]["evidence_ids"][0]
    objection = {
        "dimension": "competition",
        "claim": "a big rival exists",
        "evidence_ids": [evidence_id],
    }
    r = world.m3.post(
        f"/runs/{base['run_id']}/challenge",
        json={"user_id": world.user_id, "objection": objection},
    )
    run = world.wait(r.json()["run_id"])
    assert run["state"] == "done"
    assert run["result"]["challenge_accepted"] is True
    assert agents_in(world.trace(run["run_id"])) == ["critic", "orchestrator"]

    # A claim citing evidence that was never retrieved is not accepted.
    fake = {**objection, "evidence_ids": ["card_made0up#c1"]}
    r = world.m3.post(
        f"/runs/{base['run_id']}/challenge", json={"user_id": world.user_id, "objection": fake}
    )
    assert world.wait(r.json()["run_id"])["result"]["challenge_accepted"] is False


def test_whatif_needs_a_finished_validate_run_and_a_change(world: World) -> None:
    run = world.wait(world.start_validate()["run_id"])
    url = f"/runs/{run['run_id']}/whatif"
    assert world.m3.post(url, json={"user_id": world.user_id}).status_code == 422
    discover = world.m3.post("/runs/discover", json={"user_id": world.user_id}).json()
    world.wait(discover["run_id"])
    body = {"user_id": world.user_id, "estimated_hours": 10}
    assert world.m3.post(f"/runs/{discover['run_id']}/whatif", json=body).status_code == 409


# --------------------------------------------------------------------- Discover


def test_discover_creates_generated_ideas(world: World) -> None:
    r = world.m3.post("/runs/discover", json={"user_id": world.user_id})
    assert r.status_code == 202
    run = world.wait(r.json()["run_id"])
    assert run["state"] == "done", run["error"]
    ideas = run["result"]["ideas"]
    assert len(ideas) >= 1
    stored = world.m2.get("/ideas", params={"user_id": world.user_id}).json()
    generated = {i["id"] for i in stored if i["source"] == "generated"}
    assert {i["idea_id"] for i in ideas} == generated
    called = agents_in(world.trace(run["run_id"]))
    assert {"scout.hn", "scout.github", "scout.yc", "niche_analyst", "generator"} <= set(called)
    # Survivors went through Validate (one child run each) and are ranked by verdict.
    order = {"GO": 0, "PIVOT": 1, "INSUFFICIENT_EVIDENCE": 2, "NO-GO": 3}
    assert all(i["state"] == "done" and i["verdict"] in order for i in ideas)
    keys = [(order[i["verdict"]], -i["score"]) for i in ideas]
    assert keys == sorted(keys)
    for idea in ideas:
        child = world.m3.get(f"/runs/{idea['validate_run_id']}", params={"user_id": world.user_id})
        assert child.json()["workflow"] == "validate"


# ------------------------------------------------------------- access and errors


def test_other_users_cannot_see_or_steer_a_run(world: World) -> None:
    run = world.start_validate()
    run_id = run["run_id"]
    assert world.m3.get(f"/runs/{run_id}", params={"user_id": "u_other"}).status_code == 404
    body = {"user_id": "u_other", "approve": True}
    assert world.m3.post(f"/runs/{run_id}/approval", json=body).status_code == 404
    world.wait(run_id)


def test_unknown_idea_or_profile_is_a_clear_404(world: World) -> None:
    body = {"user_id": world.user_id, "idea_id": "idea_000000000000", "version": 1}
    assert world.m3.post("/runs/validate", json=body).status_code == 404
    body = {"user_id": "u_noprofile", "idea_id": world.idea_id, "version": 1}
    assert world.m3.post("/runs/validate", json=body).status_code == 404


def test_events_stream_replays_the_whole_run(world: World) -> None:
    run = world.wait(world.start_validate()["run_id"])
    with world.m3.stream(
        "GET", f"/runs/{run['run_id']}/events", params={"user_id": world.user_id}
    ) as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        body = "".join(r.iter_text())
    assert body.count("event: state") >= 6
    assert "event: step" in body
    assert '"state": "done"' in body


def test_health_and_ready(world: World) -> None:
    assert world.m3.get("/health").json() == {"status": "ok"}
    assert world.m3.get("/ready").json() == {"status": "ready"}


def test_a_stream_opened_during_the_run_ends_with_the_final_state(world: World) -> None:
    run = world.m3.post("/runs/discover", json={"user_id": world.user_id}).json()
    with world.m3.stream(
        "GET", f"/runs/{run['run_id']}/events", params={"user_id": world.user_id}
    ) as r:
        body = "".join(r.iter_text())
    events = [line for line in body.splitlines() if line.startswith("data:")]
    assert '"state": "done"' in events[-1]
    # Every event exactly once, in order.
    seqs = [int(line.split('"seq": ')[1].split(",")[0]) for line in events]
    assert seqs == list(range(len(seqs)))
    world.wait(run["run_id"])
