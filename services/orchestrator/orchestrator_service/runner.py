"""Calling agents: timeout, retries with backoff, parallel fan-out, tracing and budget.

Every attempt, failed or not, becomes one trace step and is charged to the budget, so
the trace shows exactly what happened and what it cost.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypeVar

from ideagate_common.tracing import Budget, Tracer, Usage

from .agents import Agent, AgentOutput

C = TypeVar("C")
T = TypeVar("T")


@dataclass(frozen=True)
class RetryPolicy:
    timeout_s: float = 30.0
    retries: int = 2  # extra attempts after the first one
    backoff_s: float = 0.5  # wait before retry n is backoff_s * 2**(n-1)


class AgentFailed(Exception):
    def __init__(self, agent: str, attempts: int, error: str) -> None:
        super().__init__(f"{agent} failed after {attempts} attempt(s): {error}")
        self.agent = agent
        self.attempts = attempts
        self.error = error


async def call_agent(
    agent: Agent[C, T],
    ctx: C,
    *,
    tracer: Tracer,
    budget: Budget,
    policy: RetryPolicy,
    input_summary: str = "",
    parent_step: int | None = None,
) -> AgentOutput[T]:
    timeout_s = policy.timeout_s * agent.timeout_factor
    for attempt in range(policy.retries + 1):
        start = time.perf_counter()
        try:
            out = await asyncio.wait_for(agent.run(ctx), timeout=timeout_s)
        except Exception as exc:  # a timeout or any agent error: trace it, maybe retry
            error = (
                f"timeout after {timeout_s}s"
                if isinstance(exc, TimeoutError)
                else f"{type(exc).__name__}: {exc}"
            )
            budget.charge(Usage(steps=1))
            await tracer.record(
                agent=agent.name,
                kind=agent.kind,
                tool=agent.tool,
                input=input_summary,
                latency_ms=_ms_since(start),
                retries=attempt,
                error=error,
                parent_step=parent_step,
            )
            if attempt == policy.retries:
                raise AgentFailed(agent.name, attempt + 1, error) from exc
            await asyncio.sleep(policy.backoff_s * 2**attempt)
            continue

        budget.charge(out.usage())
        await tracer.record(
            agent=agent.name,
            kind=agent.kind,
            tool=agent.tool,
            input=input_summary,
            output=out.summary,
            tokens_in=out.tokens_in,
            tokens_out=out.tokens_out,
            cost_usd=out.cost_usd,
            latency_ms=_ms_since(start),
            retries=attempt,
            model=out.model,
            parent_step=parent_step,
        )
        return out
    raise AssertionError("unreachable: the loop returns or raises")


async def call_parallel(
    agents: Sequence[Agent[C, T]],
    ctx: C,
    *,
    tracer: Tracer,
    budget: Budget,
    policy: RetryPolicy,
    input_summary: str = "",
    parent_step: int | None = None,
) -> list[AgentOutput[T] | AgentFailed]:
    """Run agents at the same time. One agent failing does not cancel the others: the
    caller gets its AgentFailed in that agent's position and decides what to do."""
    results = await asyncio.gather(
        *(
            call_agent(
                a,
                ctx,
                tracer=tracer,
                budget=budget,
                policy=policy,
                input_summary=input_summary,
                parent_step=parent_step,
            )
            for a in agents
        ),
        return_exceptions=True,
    )
    out: list[AgentOutput[T] | AgentFailed] = []
    for result in results:
        if isinstance(result, AgentFailed | AgentOutput):
            out.append(result)
        else:  # a bug, not an agent failure: do not hide it
            raise result
    return out


def plan(agents: Sequence[Agent[C, T]]) -> Usage:
    """Expected cost of running these agents once, for the budget check."""
    total = Usage()
    for agent in agents:
        total = total + agent.estimate
    return total


def _ms_since(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)
