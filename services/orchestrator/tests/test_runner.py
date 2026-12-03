"""Retries, timeouts and parallel calls, with small fake agents."""

from __future__ import annotations

import asyncio

import pytest

from ideagate_common.tracing import Budget, BudgetLimits, MemorySink, Tracer, Usage
from orchestrator_service.agents import Agent, AgentOutput
from orchestrator_service.runner import AgentFailed, RetryPolicy, call_agent, call_parallel, plan

FAST = RetryPolicy(timeout_s=0.2, retries=2, backoff_s=0.0)


def tools() -> tuple[Tracer, MemorySink, Budget]:
    sink = MemorySink()
    limits = BudgetLimits(max_steps=100, max_tokens=10**6, max_cost_usd=10, max_pages=100)
    return Tracer("run_000000000001", sink), sink, Budget(limits)


class Flaky(Agent[None, str]):
    """Fails `failures` times, then answers."""

    estimate = Usage(steps=1, tokens=50)

    def __init__(self, name: str, failures: int, delay: float = 0.0) -> None:
        self.name = name
        self.failures = failures
        self.delay = delay
        self.calls = 0

    async def run(self, ctx: None) -> AgentOutput[str]:
        self.calls += 1
        await asyncio.sleep(self.delay)
        if self.calls <= self.failures:
            raise RuntimeError("model overloaded")
        return AgentOutput("ok", tokens_in=30, tokens_out=10, cost_usd=0.001, summary="ok")


def test_retry_until_success_and_trace_every_attempt() -> None:
    tracer, sink, budget = tools()
    agent = Flaky("a", failures=2)
    out = asyncio.run(call_agent(agent, None, tracer=tracer, budget=budget, policy=FAST))
    assert out.value == "ok"
    assert agent.calls == 3
    assert [r.retries for r in sink.records] == [0, 1, 2]
    assert [r.error is None for r in sink.records] == [False, False, True]
    assert budget.used.steps == 3  # failed attempts count too
    assert budget.used.tokens == 40


def test_gives_up_after_the_last_retry() -> None:
    tracer, sink, budget = tools()
    call = call_agent(Flaky("a", 99), None, tracer=tracer, budget=budget, policy=FAST)
    with pytest.raises(AgentFailed, match="after 3 attempt"):
        asyncio.run(call)
    assert len(sink.records) == 3


def test_timeout_counts_as_a_failure() -> None:
    tracer, sink, budget = tools()
    slow = Flaky("slow", failures=0, delay=1.0)
    policy = RetryPolicy(timeout_s=0.05, retries=0, backoff_s=0)
    call = call_agent(slow, None, tracer=tracer, budget=budget, policy=policy)
    with pytest.raises(AgentFailed, match="timeout"):
        asyncio.run(call)
    assert sink.records[0].error == "timeout after 0.05s"


def test_parallel_runs_at_the_same_time_and_keeps_failures_in_place() -> None:
    tracer, _, budget = tools()
    agents = [Flaky("a", 0, delay=0.1), Flaky("b", 99), Flaky("c", 0, delay=0.1)]
    policy = RetryPolicy(timeout_s=1, retries=0, backoff_s=0)

    async def go() -> tuple[float, list[AgentOutput[str] | AgentFailed]]:
        loop = asyncio.get_running_loop()
        start = loop.time()
        results = await call_parallel(agents, None, tracer=tracer, budget=budget, policy=policy)
        return loop.time() - start, results

    elapsed, results = asyncio.run(go())
    assert elapsed < 0.18  # two 0.1 s agents ran together, not one after the other
    assert isinstance(results[0], AgentOutput)
    assert isinstance(results[1], AgentFailed)
    assert isinstance(results[2], AgentOutput)


def test_plan_sums_the_estimates() -> None:
    assert plan([Flaky("a", 0), Flaky("b", 0)]) == Usage(steps=2, tokens=100)
