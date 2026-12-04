"""The workflows of M3 as explicit state machines (pure code, no I/O).

A workflow is an ordered list of step states. A run moves through them one event at
a time; `transition` is the only place that decides the next state, so every legal and
illegal move can be unit-tested without starting any service.

    Validate:   CHECKING_CACHE -> RETRIEVING -> SCORING -> CRITIQUING -> DECIDING -> DONE
                CHECKING_CACHE --cache_hit--> DONE
    Discover:   SCOUTING -> ANALYSING -> GENERATING -> VALIDATING -> DONE
    What-if:    DECIDING -> DONE                     (re-uses the stored scores)
    Challenge:  CRITIQUING -> DECIDING -> DONE       (re-uses evidence and scores)

    Any step --budget_exceeded--> NEEDS_APPROVAL --approved--> same step again
                                                 --rejected--> CANCELLED
    Any step --step_failed--> FAILED
"""

from __future__ import annotations

from enum import StrEnum


class Workflow(StrEnum):
    VALIDATE = "validate"
    DISCOVER = "discover"
    WHATIF = "whatif"
    CHALLENGE = "challenge"


class RunState(StrEnum):
    CREATED = "created"
    CHECKING_CACHE = "checking_cache"
    RETRIEVING = "retrieving"
    SCORING = "scoring"
    CRITIQUING = "critiquing"
    DECIDING = "deciding"
    SCOUTING = "scouting"
    ANALYSING = "analysing"
    GENERATING = "generating"
    VALIDATING = "validating"  # Discover: survivors go through Validate, then ranked
    NEEDS_APPROVAL = "needs_approval"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Event(StrEnum):
    START = "start"
    STEP_DONE = "step_done"
    CACHE_HIT = "cache_hit"
    STEP_FAILED = "step_failed"
    BUDGET_EXCEEDED = "budget_exceeded"
    APPROVED = "approved"
    REJECTED = "rejected"


STEPS: dict[Workflow, tuple[RunState, ...]] = {
    Workflow.VALIDATE: (
        RunState.CHECKING_CACHE,
        RunState.RETRIEVING,
        RunState.SCORING,
        RunState.CRITIQUING,
        RunState.DECIDING,
    ),
    Workflow.DISCOVER: (
        RunState.SCOUTING,
        RunState.ANALYSING,
        RunState.GENERATING,
        RunState.VALIDATING,
    ),
    Workflow.WHATIF: (RunState.DECIDING,),
    Workflow.CHALLENGE: (RunState.CRITIQUING, RunState.DECIDING),
}

TERMINAL = frozenset({RunState.DONE, RunState.FAILED, RunState.CANCELLED})


class InvalidTransition(Exception):
    """The event is not allowed in the current state (a bug in the caller)."""


def transition(
    workflow: Workflow,
    state: RunState,
    event: Event,
    *,
    paused_step: RunState | None = None,
) -> RunState:
    """The next state of a run. `paused_step` is the step that waits for approval."""
    steps = STEPS[workflow]
    if state is RunState.CREATED and event is Event.START:
        next_state: RunState | None = steps[0]
    elif state is RunState.NEEDS_APPROVAL:
        next_state = _after_approval(steps, event, paused_step)
    elif state in steps:  # not terminal, and a step of this workflow
        next_state = _after_step(steps, state, event)
    else:
        next_state = None
    if next_state is None:
        raise InvalidTransition(f"{workflow}: {event} is not allowed in {state}")
    return next_state


def _after_approval(
    steps: tuple[RunState, ...], event: Event, paused_step: RunState | None
) -> RunState | None:
    if event is Event.APPROVED and paused_step is not None and paused_step in steps:
        return paused_step
    if event is Event.REJECTED:
        return RunState.CANCELLED
    return None


def _after_step(steps: tuple[RunState, ...], state: RunState, event: Event) -> RunState | None:
    if event is Event.STEP_DONE:
        index = steps.index(state)
        return steps[index + 1] if index + 1 < len(steps) else RunState.DONE
    if event is Event.CACHE_HIT:
        return RunState.DONE if state is RunState.CHECKING_CACHE else None
    return {
        Event.STEP_FAILED: RunState.FAILED,
        Event.BUDGET_EXCEEDED: RunState.NEEDS_APPROVAL,
    }.get(event)
