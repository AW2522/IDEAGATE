from __future__ import annotations

import asyncio

from ideagate_common.schemas import TraceRecord
from ideagate_common.tracing import MAX_TEXT, Budget, BudgetLimits, MemorySink, Tracer, Usage

LIMITS = BudgetLimits(max_steps=10, max_tokens=1000, max_cost_usd=0.10, max_pages=5)


def test_tracer_numbers_steps_under_one_run_id() -> None:
    sink = MemorySink()
    tracer = Tracer("run_000000000001", sink)

    async def go() -> None:
        await tracer.record(agent="orchestrator", kind="decision", output="start")
        await tracer.record(agent="scorer.risk", kind="llm_call", tokens_in=10, parent_step=0)

    asyncio.run(go())
    assert [r.step_id for r in sink.records] == [0, 1]
    assert {r.run_id for r in sink.records} == {"run_000000000001"}
    assert sink.records[1].parent_step == 0


def test_long_text_is_cut() -> None:
    sink = MemorySink()
    asyncio.run(
        Tracer("run_000000000001", sink).record(agent="a", kind="decision", input="x" * 9999)
    )
    assert len(sink.records[0].input) == MAX_TEXT


def test_a_failing_sink_does_not_stop_the_run() -> None:
    class BrokenSink:
        async def write(self, record: TraceRecord) -> None:
            raise ConnectionError("M13 down")

    tracer = Tracer("run_000000000001", BrokenSink())
    record = asyncio.run(tracer.record(agent="a", kind="decision"))
    assert record.step_id == 0
    assert tracer.dropped == 1


def test_budget_reports_the_first_limit_that_would_be_exceeded() -> None:
    budget = Budget(LIMITS)
    assert budget.overrun() is None
    budget.charge(Usage(steps=1, tokens=900))
    assert budget.overrun(Usage(tokens=100)) is None  # exactly at the limit is allowed
    reason = budget.overrun(Usage(tokens=101))
    assert reason is not None and reason.startswith("tokens")
    budget.charge(Usage(cost_usd=0.2))
    assert budget.overrun() is not None and "cost_usd" in str(budget.overrun())


def test_grant_more_adds_one_original_budget_each_time() -> None:
    budget = Budget(LIMITS)
    budget.grant_more()
    budget.grant_more()
    assert budget.limits.max_tokens == 3000
    assert budget.limits.max_steps == 30


def test_one_approval_always_covers_the_waiting_step() -> None:
    budget = Budget(LIMITS)
    big_step = Usage(steps=1, tokens=5000)
    assert budget.overrun(big_step) is not None
    budget.grant_more(big_step)
    assert budget.overrun(big_step) is None
