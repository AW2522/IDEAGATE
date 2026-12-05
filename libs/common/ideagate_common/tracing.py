"""Tracing and budgets for agent runs (M13 first part, Guide 2.3).

Every agent, tool and model step of a run becomes one TraceRecord under the run id.
A Tracer numbers the steps and hands each record to a sink (memory in tests, the M13
service over HTTP in the cluster). A Budget tracks what a run has spent so the
orchestrator can stop and ask the user before it goes over its limits.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from .schemas import TraceRecord

log = logging.getLogger(__name__)

StepKind = Literal["tool_call", "llm_call", "decision"]

# Long prompts and outputs are cut so one trace file stays small and readable.
MAX_TEXT = 2000


class TraceSink(Protocol):
    """Where trace records go."""

    async def write(self, record: TraceRecord) -> None: ...


class MemorySink:
    """Keeps records in a list. Used by tests and for local runs without M13."""

    def __init__(self) -> None:
        self.records: list[TraceRecord] = []

    async def write(self, record: TraceRecord) -> None:
        self.records.append(record)


class Tracer:
    """Writes the steps of one run, numbered from 0, to a sink.

    A sink failure is logged and counted but never stops the run: losing a trace line
    is better than losing the user's verdict. `dropped` shows how many were lost.
    """

    def __init__(self, run_id: str, sink: TraceSink) -> None:
        self.run_id = run_id
        self._sink = sink
        self._next_step = 0
        self.dropped = 0

    async def record(
        self,
        *,
        agent: str,
        kind: StepKind,
        tool: str | None = None,
        input: str = "",
        output: str = "",
        tokens_in: int = 0,
        tokens_out: int = 0,
        cost_usd: float = 0.0,
        latency_ms: int = 0,
        retries: int = 0,
        model: str | None = None,
        cache_hit: bool = False,
        error: str | None = None,
        parent_step: int | None = None,
        full: bool = False,
    ) -> TraceRecord:
        # `full` keeps input and output whole: recorded tool results that replay re-uses.
        limit = None if full else MAX_TEXT
        record = TraceRecord(
            run_id=self.run_id,
            step_id=self._next_step,
            parent_step=parent_step,
            agent=agent,
            kind=kind,
            tool=tool,
            input=input[:limit],
            output=output[:limit],
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            retries=retries,
            model=model,
            cache_hit=cache_hit,
            error=error[:MAX_TEXT] if error else None,
            ts=datetime.now(UTC),
        )
        self._next_step += 1
        try:
            await self._sink.write(record)
        except Exception:  # tracing must never break the run itself
            self.dropped += 1
            log.exception("trace step %s of %s was not stored", record.step_id, self.run_id)
        return record


# ----------------------------------------------------------------------- budgets


@dataclass(frozen=True)
class Usage:
    """Resources spent (or expected to be spent) by a run or a step."""

    steps: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    pages: int = 0

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            steps=self.steps + other.steps,
            tokens=self.tokens + other.tokens,
            cost_usd=round(self.cost_usd + other.cost_usd, 6),
            pages=self.pages + other.pages,
        )


@dataclass(frozen=True)
class BudgetLimits:
    """Upper limits for one run (Guide: budgets on tokens, pages, steps and cost)."""

    max_steps: int
    max_tokens: int
    max_cost_usd: float
    max_pages: int


class Budget:
    """What a run may spend and what it has spent so far."""

    def __init__(self, limits: BudgetLimits) -> None:
        self.limits = limits
        self._original = limits
        self.used = Usage()

    def charge(self, usage: Usage) -> None:
        self.used = self.used + usage

    def overrun(self, planned: Usage | None = None) -> str | None:
        """The first limit that `used + planned` goes over, as text, or None if all fit."""
        total = self.used + (planned or Usage())
        checks = (
            ("steps", total.steps, self.limits.max_steps),
            ("tokens", total.tokens, self.limits.max_tokens),
            ("cost_usd", total.cost_usd, self.limits.max_cost_usd),
            ("pages", total.pages, self.limits.max_pages),
        )
        for name, value, limit in checks:
            if value > limit:
                return f"{name} {value} would exceed the limit of {limit}"
        return None

    def grant_more(self, planned: Usage | None = None) -> None:
        """The user approved going on: add one more budget of the original size, and at
        least enough for the waiting step, so one approval is always enough for it."""
        original, used = self._original, self.used
        planned = planned or Usage()
        self.limits = BudgetLimits(
            max_steps=max(self.limits.max_steps + original.max_steps, used.steps + planned.steps),
            max_tokens=max(
                self.limits.max_tokens + original.max_tokens, used.tokens + planned.tokens
            ),
            max_cost_usd=round(
                max(
                    self.limits.max_cost_usd + original.max_cost_usd,
                    used.cost_usd + planned.cost_usd,
                ),
                6,
            ),
            max_pages=max(self.limits.max_pages + original.max_pages, used.pages + planned.pages),
        )
