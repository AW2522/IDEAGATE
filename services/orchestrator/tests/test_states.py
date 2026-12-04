"""The state machines are pure functions: every legal and illegal move is checked here."""

from __future__ import annotations

import pytest

from orchestrator_service.states import (
    STEPS,
    Event,
    InvalidTransition,
    RunState,
    Workflow,
    transition,
)

S = RunState


def walk(workflow: Workflow) -> list[RunState]:
    """Follow STEP_DONE from the start to the end."""
    state = transition(workflow, S.CREATED, Event.START)
    seen = [state]
    while state is not S.DONE:
        state = transition(workflow, state, Event.STEP_DONE)
        seen.append(state)
    return seen


def test_validate_happy_path() -> None:
    assert walk(Workflow.VALIDATE) == [
        S.CHECKING_CACHE,
        S.RETRIEVING,
        S.SCORING,
        S.CRITIQUING,
        S.DECIDING,
        S.DONE,
    ]


def test_discover_happy_path() -> None:
    assert walk(Workflow.DISCOVER) == [S.SCOUTING, S.ANALYSING, S.GENERATING, S.VALIDATING, S.DONE]


def test_reruns_only_contain_the_changed_steps() -> None:
    assert walk(Workflow.WHATIF) == [S.DECIDING, S.DONE]
    assert walk(Workflow.CHALLENGE) == [S.CRITIQUING, S.DECIDING, S.DONE]


def test_cache_hit_ends_validate_early_but_only_from_the_cache_step() -> None:
    assert transition(Workflow.VALIDATE, S.CHECKING_CACHE, Event.CACHE_HIT) is S.DONE
    with pytest.raises(InvalidTransition):
        transition(Workflow.VALIDATE, S.SCORING, Event.CACHE_HIT)


@pytest.mark.parametrize("workflow", list(Workflow))
def test_any_step_can_fail_or_pause_for_budget(workflow: Workflow) -> None:
    for step in STEPS[workflow]:
        assert transition(workflow, step, Event.STEP_FAILED) is S.FAILED
        assert transition(workflow, step, Event.BUDGET_EXCEEDED) is S.NEEDS_APPROVAL


def test_approval_resumes_the_paused_step_and_rejection_cancels() -> None:
    wf = Workflow.VALIDATE
    resumed = transition(wf, S.NEEDS_APPROVAL, Event.APPROVED, paused_step=S.SCORING)
    assert resumed is S.SCORING
    assert transition(wf, S.NEEDS_APPROVAL, Event.REJECTED) is S.CANCELLED
    with pytest.raises(InvalidTransition):  # must know where to resume
        transition(wf, S.NEEDS_APPROVAL, Event.APPROVED)
    with pytest.raises(InvalidTransition):  # a step of another workflow
        transition(wf, S.NEEDS_APPROVAL, Event.APPROVED, paused_step=S.SCOUTING)


@pytest.mark.parametrize("state", [S.DONE, S.FAILED, S.CANCELLED])
def test_terminal_states_accept_no_events(state: RunState) -> None:
    for event in Event:
        with pytest.raises(InvalidTransition):
            transition(Workflow.VALIDATE, state, event)


def test_steps_of_another_workflow_are_rejected() -> None:
    with pytest.raises(InvalidTransition):
        transition(Workflow.DISCOVER, S.SCORING, Event.STEP_DONE)
    with pytest.raises(InvalidTransition):
        transition(Workflow.VALIDATE, S.CREATED, Event.STEP_DONE)
