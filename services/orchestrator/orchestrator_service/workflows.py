"""M3 Orchestrator: drives Validate, Discover, What-if and Challenge runs.

How a run works:
1. The API creates a Run and starts `_drive` as a background task, then answers 202.
2. `_drive` loops: for the current step state it first checks the budget against the
   step's planned cost. If it would go over, the run moves to NEEDS_APPROVAL and waits
   for the user. Otherwise the step handler runs and returns an Event.
3. `states.transition` turns (state, event) into the next state. Every transition and
   every agent call is a trace step (M13), and is also pushed to the run's event list,
   which the SSE endpoint streams to the browser.

Runs live in memory in this process (one replica); the durable record of a run is its
trace in M13. Decisions about labels are never made here: M11 decides the verdict.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from ideagate_common.schemas import (
    Dimension,
    DimensionScore,
    EvidenceItem,
    Objection,
    TraceRecord,
    VerdictRequest,
    WhatIfRequest,
)
from ideagate_common.tracing import Budget, BudgetLimits, Tracer, Usage

from .agents import (
    STUB_RUBRICS,
    Agent,
    AgentOutput,
    AgentSet,
    DiscoverContext,
    ValidateContext,
)
from .clients import Services, UpstreamError
from .runner import AgentFailed, RetryPolicy, call_agent, call_parallel, plan
from .states import TERMINAL, Event, RunState, Workflow, transition

log = logging.getLogger(__name__)

StepFn = Callable[[], Awaitable[Event]]


class RunNotFound(Exception):
    pass


class RunConflict(Exception):
    """The run is not in a state that allows this action."""


class StepError(Exception):
    """A step cannot continue (for example every scout failed)."""


@dataclass
class Run:
    id: str
    user_id: str
    workflow: Workflow
    budget: Budget
    tracer: Tracer
    state: RunState = RunState.CREATED
    paused_step: RunState | None = None
    pause_reason: str | None = None
    error: str | None = None
    result: dict[str, Any] | None = None
    # Kept after a Validate run so What-if and Challenge re-use it instead of re-running.
    request: VerdictRequest | None = None
    evidence: list[EvidenceItem] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    decision: asyncio.Future[bool] | None = None
    task: asyncio.Task[None] | None = None
    # Set once the run has published its last event; ends every live stream.
    closed: bool = False
    _changed: asyncio.Condition = field(default_factory=asyncio.Condition)

    async def publish(self, event: dict[str, Any]) -> None:
        async with self._changed:
            self.events.append({"seq": len(self.events), **event})
            self._changed.notify_all()

    async def close(self) -> None:
        async with self._changed:
            self.closed = True
            self._changed.notify_all()

    async def follow(self, heartbeat_s: float = 15.0) -> AsyncIterator[dict[str, Any] | None]:
        """All events from the start, then new ones as they come, until the run ends.
        Yields None when nothing happened for `heartbeat_s` (keeps proxies from closing)."""
        seen = 0
        while True:
            async with self._changed:
                if seen == len(self.events) and not self.closed:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self._changed.wait(), heartbeat_s)
                fresh = self.events[seen:]
                seen = len(self.events)
                finished = self.closed
            if not fresh and not finished:
                yield None
            for event in fresh:
                yield event
            if finished and seen == len(self.events):
                return

    def snapshot(self) -> dict[str, Any]:
        used, limits = self.budget.used, self.budget.limits
        return {
            "run_id": self.id,
            "workflow": self.workflow.value,
            "state": self.state.value,
            "paused_step": self.paused_step.value if self.paused_step else None,
            "pause_reason": self.pause_reason,
            "error": self.error,
            "result": self.result,
            "budget": {
                "used": {
                    "steps": used.steps,
                    "tokens": used.tokens,
                    "cost_usd": used.cost_usd,
                    "pages": used.pages,
                },
                "limits": {
                    "steps": limits.max_steps,
                    "tokens": limits.max_tokens,
                    "cost_usd": limits.max_cost_usd,
                    "pages": limits.max_pages,
                },
            },
        }


class _RunSink:
    """Sends each trace step to the run's live event list and then to M13."""

    def __init__(self, run_ref: list[Run], services: Services) -> None:
        self._run_ref = run_ref
        self._services = services

    async def write(self, record: TraceRecord) -> None:
        if self._run_ref:
            await self._run_ref[0].publish(
                {
                    "type": "step",
                    "step_id": record.step_id,
                    "agent": record.agent,
                    "kind": record.kind,
                    "tool": record.tool,
                    "output": record.output[:200],
                    "tokens": record.tokens_in + record.tokens_out,
                    "cost_usd": record.cost_usd,
                    "latency_ms": record.latency_ms,
                    "retries": record.retries,
                    "error": record.error,
                }
            )
        await self._services.write(record)


@dataclass(frozen=True)
class OrchestratorSettings:
    limits: BudgetLimits
    policy: RetryPolicy
    approval_timeout_s: float = 3600.0
    max_runs_kept: int = 500


class Orchestrator:
    def __init__(
        self, services: Services, agents: AgentSet, settings: OrchestratorSettings
    ) -> None:
        self.services = services
        self.agents = agents
        self.settings = settings
        self.runs: dict[str, Run] = {}

    # ================================================================ public

    async def start_validate(
        self,
        user_id: str,
        idea_id: str,
        version: int,
        limits: BudgetLimits | None = None,
        use_cache: bool = True,
    ) -> Run:
        # Checked before the run exists, so a missing profile or idea is a clear 4xx.
        profile, profile_version = await self.services.get_profile(user_id)
        idea_text = await self.services.get_idea_text(idea_id, version, user_id)
        run = await self._new_run(user_id, Workflow.VALIDATE, limits)
        ctx = ValidateContext(profile=profile, idea_text=idea_text)
        steps = self._validate_steps(run, ctx, idea_id, version, profile_version, use_cache)
        self._launch(run, steps)
        return run

    async def start_discover(self, user_id: str, limits: BudgetLimits | None = None) -> Run:
        profile, _ = await self.services.get_profile(user_id)
        run = await self._new_run(user_id, Workflow.DISCOVER, limits)
        ctx = DiscoverContext(profile=profile, run_id=run.id)
        self._launch(run, self._discover_steps(run, ctx))
        return run

    async def start_whatif(
        self,
        user_id: str,
        base_run_id: str,
        score_changes: dict[Dimension, float],
        estimated_hours: float | None,
        remove_risk_blockers: bool,
    ) -> Run:
        """Re-run only the verdict step with changed inputs: no agent runs again."""
        base, base_request = self._finished_validate(user_id, base_run_id)
        run = await self._new_run(user_id, Workflow.WHATIF, None)

        async def deciding() -> Event:
            request = WhatIfRequest(
                base=base_request.model_copy(update={"run_id": run.id}),
                score_changes=score_changes,
                estimated_hours=estimated_hours,
                remove_risk_blockers=remove_risk_blockers,
            )
            verdict = await self._timed_tool(
                run, "m11.whatif", self.services.whatif(request), request
            )
            run.result = {"verdict": verdict.model_dump(mode="json"), "base_run_id": base.id}
            return Event.STEP_DONE

        self._launch(run, {RunState.DECIDING: (Usage(steps=1), deciding)})
        return run

    async def start_challenge(self, user_id: str, base_run_id: str, objection: Objection) -> Run:
        """Re-run only the critic and the verdict, re-using evidence and scores."""
        base, base_request = self._finished_validate(user_id, base_run_id)
        run = await self._new_run(user_id, Workflow.CHALLENGE, None)
        ctx = ValidateContext(
            profile=base_request.profile, idea_text="", evidence=base.evidence, challenge=objection
        )
        accepted: list[Objection] = []

        async def critiquing() -> Event:
            out = await call_agent(
                self.agents.critic,
                ctx,
                tracer=run.tracer,
                budget=run.budget,
                policy=self.settings.policy,
                input_summary=f"challenge on {objection.dimension.value}: {objection.claim}",
            )
            accepted.extend(out.value)
            return Event.STEP_DONE

        async def deciding() -> Event:
            request = base_request.model_copy(
                update={
                    "run_id": run.id,
                    "accepted_objections": [*base_request.accepted_objections, *accepted],
                }
            )
            verdict = await self._timed_tool(
                run, "m11.verdict", self.services.verdict(request), request
            )
            run.result = {
                "verdict": verdict.model_dump(mode="json"),
                "base_run_id": base.id,
                "challenge_accepted": bool(accepted),
            }
            return Event.STEP_DONE

        self._launch(
            run,
            {
                RunState.CRITIQUING: (plan([self.agents.critic]), critiquing),
                RunState.DECIDING: (Usage(steps=1), deciding),
            },
        )
        return run

    def get(self, run_id: str, user_id: str) -> Run:
        """Another user's run looks exactly like a missing one."""
        run = self.runs.get(run_id)
        if run is None or run.user_id != user_id:
            raise RunNotFound(run_id)
        return run

    async def decide(self, run_id: str, user_id: str, approve: bool) -> Run:
        run = self.get(run_id, user_id)
        if run.state is not RunState.NEEDS_APPROVAL or run.decision is None or run.decision.done():
            raise RunConflict("run is not waiting for approval")
        run.decision.set_result(approve)
        await asyncio.sleep(0)  # let the run react before answering
        return run

    def shutdown(self) -> None:
        for run in self.runs.values():
            if run.task and not run.task.done():
                run.task.cancel()

    # ============================================================== internals

    async def _new_run(self, user_id: str, workflow: Workflow, limits: BudgetLimits | None) -> Run:
        run_id = f"run_{secrets.token_hex(6)}"
        ref: list[Run] = []
        tracer = Tracer(run_id, _RunSink(ref, self.services))
        run = Run(
            id=run_id,
            user_id=user_id,
            workflow=workflow,
            budget=Budget(limits or self.settings.limits),
            tracer=tracer,
        )
        ref.append(run)
        await self.services.trace_start(run_id, user_id, workflow.value)
        self._forget_old_runs()
        self.runs[run_id] = run
        return run

    def _forget_old_runs(self) -> None:
        finished = [r for r in self.runs.values() if r.state in TERMINAL]
        for run in finished[: max(0, len(self.runs) + 1 - self.settings.max_runs_kept)]:
            del self.runs[run.id]

    def _finished_validate(self, user_id: str, run_id: str) -> tuple[Run, VerdictRequest]:
        """A finished Validate run and the verdict request it stored, for a re-run."""
        base = self.get(run_id, user_id)
        if base.workflow is not Workflow.VALIDATE or base.state is not RunState.DONE:
            raise RunConflict("only a finished Validate run can be re-run")
        if base.request is None:
            raise RunConflict("this verdict came from the cache; validate with use_cache=false")
        return base, base.request

    def _launch(self, run: Run, steps: dict[RunState, tuple[Usage, StepFn]]) -> None:
        run.task = asyncio.create_task(self._drive(run, steps), name=run.id)

    async def _move(self, run: Run, event: Event, note: str = "") -> None:
        old = run.state
        run.state = transition(run.workflow, old, event, paused_step=run.paused_step)
        await run.tracer.record(
            agent="orchestrator",
            kind="decision",
            input=f"{old.value} + {event.value}",
            output=f"{run.state.value}{': ' + note if note else ''}",
        )
        await run.publish({"type": "state", **run.snapshot()})

    async def _status(self, run: Run, status: str, latency_ms: int | None = None) -> None:
        try:
            await self.services.trace_status(run.id, status, latency_ms)
        except UpstreamError:
            log.warning("could not update status of %s in M13", run.id)

    async def _drive(self, run: Run, steps: dict[RunState, tuple[Usage, StepFn]]) -> None:
        started = time.perf_counter()
        try:
            await self._move(run, Event.START)
            while run.state not in TERMINAL:
                if run.state is RunState.NEEDS_APPROVAL:
                    if run.paused_step is None:
                        raise RuntimeError("run waits for approval without a paused step")
                    await self._wait_for_approval(run, steps[run.paused_step][0])
                    continue
                planned, step = steps[run.state]
                reason = run.budget.overrun(planned)
                if reason:
                    run.paused_step, run.pause_reason = run.state, reason
                    # M13 first, so whoever sees the new state also finds it in the index.
                    await self._status(run, "needs_approval")
                    await self._move(run, Event.BUDGET_EXCEEDED, reason)
                    continue
                try:
                    event = await step()
                except (AgentFailed, UpstreamError, StepError) as exc:
                    run.error = str(exc)
                    await self._move(run, Event.STEP_FAILED, run.error)
                else:
                    await self._move(run, event)
        except asyncio.CancelledError:
            run.state, run.error = RunState.CANCELLED, "service shutting down"
            raise
        except Exception:  # a bug: record it, never leave the run hanging
            log.exception("run %s crashed", run.id)
            run.state, run.error = RunState.FAILED, "internal error"
            await run.publish({"type": "state", **run.snapshot()})
        finally:
            await self._status(run, run.state.value, int((time.perf_counter() - started) * 1000))
            await run.close()

    async def _wait_for_approval(self, run: Run, planned: Usage) -> None:
        run.decision = asyncio.get_running_loop().create_future()
        try:
            approved = await asyncio.wait_for(
                asyncio.shield(run.decision), self.settings.approval_timeout_s
            )
        except TimeoutError:
            approved = False
        if approved:
            run.budget.grant_more(planned)
            await self._status(run, "running")
            await self._move(run, Event.APPROVED, "user approved one more budget")
        else:
            await self._move(run, Event.REJECTED, "user declined or did not answer")
        run.pause_reason = None

    async def _timed_tool(
        self, run: Run, tool: str, call: Awaitable[Any], request: BaseModel | None = None
    ) -> Any:
        """Calls to other services (M11) are traced as tool calls too. With `request`, the
        step records the exact input and output as JSON, so `scripts/replay.py` can re-run
        the decision later from the recorded agent results (M13 replay)."""
        start = time.perf_counter()
        error: str | None = None
        result: Any = None
        try:
            result = await call
            return result
        except UpstreamError as exc:
            error = str(exc)
            raise
        finally:
            run.budget.charge(Usage(steps=1))
            recorded = request is not None
            await run.tracer.record(
                agent="orchestrator",
                kind="tool_call",
                tool=tool,
                input=request.model_dump_json() if request is not None else "",
                output=result.model_dump_json()
                if recorded and isinstance(result, BaseModel)
                else "",
                latency_ms=int((time.perf_counter() - start) * 1000),
                error=error,
                full=recorded,
            )

    # ------------------------------------------------------------ Validate

    def _validate_steps(
        self,
        run: Run,
        ctx: ValidateContext,
        idea_id: str,
        version: int,
        profile_version: int,
        use_cache: bool,
    ) -> dict[RunState, tuple[Usage, StepFn]]:
        agents = self.agents
        policy = self.settings.policy
        state: dict[str, Any] = {}

        async def checking_cache() -> Event:
            engine, weights = await self.services.engine_versions()
            state["cache_key"] = {
                "idea_id": idea_id,
                "version": version,
                "profile_version": profile_version,
                "rubrics_version": agents.rubrics_version,
                "weights_version": weights,
                "engine_version": engine,
            }
            if not use_cache:
                await run.tracer.record(
                    agent="orchestrator", kind="decision", output="cache skipped on request"
                )
                return Event.STEP_DONE
            try:
                cached = await self.services.cache_lookup(state["cache_key"])
            except UpstreamError as exc:  # the cache only saves work; a miss is safe
                cached = None
                log.warning("cache lookup failed: %s", exc)
            await run.tracer.record(
                agent="orchestrator",
                kind="decision",
                tool="m2.cache",
                output="cache hit" if cached else "cache miss",
                cache_hit=cached is not None,
            )
            if cached is None:
                return Event.STEP_DONE
            run.result = {"verdict": cached.model_dump(mode="json"), "cached": True}
            return Event.CACHE_HIT

        async def retrieving() -> Event:
            # M12 input rail first: no agent or model sees text the rail blocks.
            rail = await call_agent(
                agents.guard, ctx, tracer=run.tracer, budget=run.budget, policy=policy
            )
            if not rail.value.allowed:
                raise StepError("input blocked: " + "; ".join(rail.value.reasons))
            ctx.idea_text = rail.value.text
            out = await call_agent(
                agents.retriever,
                ctx,
                tracer=run.tracer,
                budget=run.budget,
                policy=policy,
                input_summary=ctx.idea_text[:200],
            )
            ctx.evidence = out.value
            run.evidence = out.value
            return Event.STEP_DONE

        async def scoring() -> Event:
            scored, hours = await asyncio.gather(
                call_parallel(
                    agents.scorers, ctx, tracer=run.tracer, budget=run.budget, policy=policy
                ),
                call_agent(
                    agents.estimator, ctx, tracer=run.tracer, budget=run.budget, policy=policy
                ),
            )
            state["scores"] = _scores_or_abstain(agents.scorers, scored)
            state["hours"] = hours.value
            return Event.STEP_DONE

        async def critiquing() -> Event:
            out = await call_agent(
                agents.critic, ctx, tracer=run.tracer, budget=run.budget, policy=policy
            )
            state["objections"] = out.value
            return Event.STEP_DONE

        async def deciding() -> Event:
            request = VerdictRequest(
                idea_id=idea_id,
                version=version,
                run_id=run.id,
                profile=ctx.profile,
                scores=state["scores"],
                n_sources=len({e.card_id for e in ctx.evidence}),
                n_platforms=len({e.source for e in ctx.evidence}),
                estimated_hours=state["hours"],
                accepted_objections=state["objections"],
                rubrics_version=agents.rubrics_version,
            )
            verdict = await self._timed_tool(
                run, "m11.verdict", self.services.verdict(request), request
            )
            await self._timed_tool(run, "m2.save_verdict", self.services.save_verdict(verdict))
            try:
                await self.services.cache_store(state["cache_key"], verdict)
            except UpstreamError as exc:
                log.warning("cache store failed: %s", exc)
            run.request = request
            run.result = {
                "verdict": verdict.model_dump(mode="json"),
                "cached": False,
                # The quotes behind the cited ids, for the verdict card's Evidence tab.
                "evidence": [e.model_dump(mode="json") for e in ctx.evidence],
            }
            return Event.STEP_DONE

        return {
            RunState.CHECKING_CACHE: (Usage(), checking_cache),
            RunState.RETRIEVING: (plan([agents.guard]) + plan([agents.retriever]), retrieving),
            RunState.SCORING: (plan(agents.scorers) + plan([agents.estimator]), scoring),
            RunState.CRITIQUING: (plan([agents.critic]), critiquing),
            RunState.DECIDING: (Usage(steps=2), deciding),
        }

    # ------------------------------------------------------------ Discover

    def _discover_steps(
        self, run: Run, ctx: DiscoverContext
    ) -> dict[RunState, tuple[Usage, StepFn]]:
        agents = self.agents
        policy = self.settings.policy

        async def scouting() -> Event:
            results = await call_parallel(
                agents.scouts, ctx, tracer=run.tracer, budget=run.budget, policy=policy
            )
            ok = [r for r in results if not isinstance(r, AgentFailed)]
            if not ok:
                raise StepError("every scout failed")
            ctx.trends = [t for r in ok for t in r.value]
            return Event.STEP_DONE

        async def analysing() -> Event:
            out = await call_agent(
                agents.niche_analyst, ctx, tracer=run.tracer, budget=run.budget, policy=policy
            )
            ctx.niches = out.value
            return Event.STEP_DONE

        async def generating() -> Event:
            out = await call_agent(
                agents.generator, ctx, tracer=run.tracer, budget=run.budget, policy=policy
            )
            ideas = []
            for draft in out.value:
                idea_id = await self._timed_tool(
                    run,
                    "m2.create_idea",
                    self.services.create_idea(run.user_id, draft.title, draft.text),
                )
                ideas.append(
                    {
                        "idea_id": idea_id,
                        "title": draft.title,
                        "niche": draft.niche,
                        "evidence_ids": list(draft.evidence_ids),
                    }
                )
            run.result = {"ideas": ideas}
            return Event.STEP_DONE

        async def validating() -> Event:
            """Survivors go through Validate (one child run each), then the
            ideas are ranked by verdict: GO first, then PIVOT, by score."""
            ideas = (run.result or {}).get("ideas", [])
            # One after another: a hosted model's per-minute token limit (Groq free tier:
            # 8,000) cannot serve several Validate runs at once.
            wait_s = self.settings.policy.timeout_s * 10
            for idea in ideas:
                child = await self.start_validate(run.user_id, idea["idea_id"], 1)
                if child.task is not None:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(asyncio.shield(child.task), timeout=wait_s)
                verdict = (child.result or {}).get("verdict") or {}
                idea.update(
                    validate_run_id=child.id,
                    state=child.state.value,
                    verdict=verdict.get("verdict"),
                    score=verdict.get("score"),
                )
            ideas.sort(key=_rank_key)
            await run.tracer.record(
                agent="orchestrator",
                kind="decision",
                output="ranked: "
                + "; ".join(f"{i['title']} = {i['verdict']} {i['score']}" for i in ideas)[:500],
            )
            run.result = {"ideas": ideas}
            return Event.STEP_DONE

        return {
            RunState.SCOUTING: (plan(agents.scouts), scouting),
            RunState.ANALYSING: (plan([agents.niche_analyst]), analysing),
            RunState.GENERATING: (plan([agents.generator]) + Usage(steps=3), generating),
            RunState.VALIDATING: (Usage(steps=1), validating),
        }


VERDICT_ORDER = {"GO": 0, "PIVOT": 1, "INSUFFICIENT_EVIDENCE": 2, "NO-GO": 3}


def _rank_key(idea: dict[str, Any]) -> tuple[int, float]:
    """GO before PIVOT before INSUFFICIENT_EVIDENCE before NO-GO; higher score first."""
    return VERDICT_ORDER.get(idea.get("verdict") or "", 4), -(idea.get("score") or 0.0)


def _scores_or_abstain(
    scorers: list[Agent[ValidateContext, DimensionScore]],
    results: list[AgentOutput[DimensionScore] | AgentFailed],
) -> list[DimensionScore]:
    """M9 rule: a scorer that cannot back a score abstains instead of guessing."""
    scores: list[DimensionScore] = []
    for agent, result in zip(scorers, results, strict=True):
        if isinstance(result, AgentFailed):
            dimension = Dimension(agent.name.removeprefix("scorer."))
            scores.append(_abstained(dimension, result.error))
        else:
            scores.append(result.value)
    return scores


def _abstained(dimension: Dimension, error: str) -> DimensionScore:
    return DimensionScore(
        dimension=dimension,
        score=0,
        confidence=0,
        reason=f"scorer failed: {error}"[:500],
        rubric_version=STUB_RUBRICS,
        model="none",
        abstained=True,
    )
