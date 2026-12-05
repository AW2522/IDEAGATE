"""Unit tests for every gate, threshold edge, sensitivity check and what-if (M11 must-have)."""

from __future__ import annotations

import pytest

from ideagate_common.schemas import (
    Dimension,
    GateStatus,
    Stability,
    VerdictLabel,
    WhatIfRequest,
)
from verdict_engine.config import VerdictConfig
from verdict_engine.engine import (
    apply_what_if,
    evaluate,
    overall_confidence,
    shift_weight,
    weighted_score,
)

from .conftest import WORKED_EXAMPLE, MakeRequest, uniform

# Competition is the least confident score in the worked example tests, so the
# "least confident score +/- 1" run moves competition.
LOW_CONF_COMPETITION = {"competition": 0.6}


# ------------------------------------------------------------ worked example (5.4)


class TestWorkedExample:
    def test_score_is_70_5_and_go(self, make_request: MakeRequest, config: VerdictConfig) -> None:
        v = evaluate(make_request(confidences=LOW_CONF_COMPETITION), config)
        assert v.score == pytest.approx(70.5)
        assert v.verdict is VerdictLabel.GO

    def test_feasibility_weight_minus_20_percent_gives_69_9(self) -> None:
        portfolio = [15.0, 15.0, 15.0, 25.0, 10.0, 20.0]
        weights = shift_weight(
            {Dimension(d): w for d, w in zip(WORKED_EXAMPLE, portfolio, strict=True)},
            Dimension.FEASIBILITY,
            -0.2,
        )
        assert weights[Dimension.FEASIBILITY] == pytest.approx(20)
        assert sum(weights.values()) == pytest.approx(100)
        values = {Dimension(d): v for d, v in WORKED_EXAMPLE.items()}
        assert weighted_score(values, weights) == pytest.approx(69.87, abs=0.01)

    def test_go_is_borderline_and_names_the_flip(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(confidences=LOW_CONF_COMPETITION), config)
        assert v.stability is Stability.BORDERLINE
        assert v.sensitivity.runs == 14  # 6 weights x 2 directions + least confident x 2
        assert any(f.startswith("feasibility weight -20%") for f in v.sensitivity.flips)

    def test_competition_to_3_is_a_stable_go_at_73_5(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        base = make_request(confidences=LOW_CONF_COMPETITION)
        v2 = apply_what_if(WhatIfRequest(base=base, score_changes={"competition": 3.0}), config)
        assert v2.version == 2
        assert v2.score == pytest.approx(73.5)
        assert v2.verdict is VerdictLabel.GO
        assert v2.stability is Stability.STABLE

    def test_what_would_make_go_proposes_a_stable_go(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(confidences=LOW_CONF_COMPETITION), config)
        assert v.what_would_make_go, "a borderline GO should get suggestions"
        best = v.what_would_make_go[0]
        assert best.new_verdict is VerdictLabel.GO
        assert best.new_score > 70


# --------------------------------------------------------------------------- gates


class TestGates:
    def test_too_few_sources_is_insufficient_evidence(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(n_sources=2), config)
        assert v.verdict is VerdictLabel.INSUFFICIENT_EVIDENCE
        assert v.gates.evidence is GateStatus.FAIL
        assert "2 independent source(s)" in v.gate_reasons[0]

    def test_single_platform_is_insufficient_evidence(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(n_platforms=1), config)
        assert v.verdict is VerdictLabel.INSUFFICIENT_EVIDENCE

    def test_evidence_gate_boundary_passes(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(n_sources=3, n_platforms=2), config)
        assert v.gates.evidence is GateStatus.PASS

    def test_abstained_dimension_says_what_is_missing(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(abstained=("competition", "risk")), config)
        assert v.verdict is VerdictLabel.INSUFFICIENT_EVIDENCE
        assert any("competition, risk" in r for r in v.gate_reasons)

    def test_too_big_for_the_team_is_no_go_with_hours_gap(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        # 10 h/week x 12 weeks x 2 people = 240 hours available
        v = evaluate(make_request(estimated_hours=300), config)
        assert v.verdict is VerdictLabel.NO_GO
        assert v.gates.feasibility is GateStatus.FAIL
        assert "gap 60 hours" in " ".join(v.gate_reasons)

    def test_effort_exactly_equal_to_hours_passes(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(estimated_hours=240), config)
        assert v.gates.feasibility is GateStatus.PASS

    def test_risk_blocker_is_no_go_and_named(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(risk_blockers=["stores medical records"]), config)
        assert v.verdict is VerdictLabel.NO_GO
        assert "stores medical records" in " ".join(v.gate_reasons)

    def test_duplicate_with_low_differentiation_is_no_go_and_named(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        values = {**WORKED_EXAMPLE, "differentiation": 2.5}
        v = evaluate(make_request(values=values, duplicate_of="Notion"), config)
        assert v.verdict is VerdictLabel.NO_GO
        assert v.gates.duplicate is GateStatus.FAIL
        assert "Notion" in " ".join(v.gate_reasons)

    def test_duplicate_passes_when_differentiation_is_3(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(duplicate_of="Notion"), config)  # differentiation 3.0
        assert v.gates.duplicate is GateStatus.PASS

    def test_evidence_gate_is_checked_before_feasibility(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(n_sources=1, estimated_hours=10_000), config)
        assert v.verdict is VerdictLabel.INSUFFICIENT_EVIDENCE
        assert v.gates.feasibility is GateStatus.FAIL  # still reported on the card

    def test_same_idea_differs_by_student(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        """Description 2: GO for a team with 200 hours, NO-GO for a solo student with 20."""
        team = make_request(hours_per_week=10, weeks=10, team_size=2, estimated_hours=150)
        solo = make_request(hours_per_week=2, weeks=10, team_size=1, estimated_hours=150)
        assert evaluate(team, config).verdict is VerdictLabel.GO
        assert evaluate(solo, config).verdict is VerdictLabel.NO_GO


# ------------------------------------------------------- thresholds and confidence


class TestThresholds:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (3.5, VerdictLabel.GO),  # exactly T_go = 70
            (3.4995, VerdictLabel.PIVOT),  # 69.99
            (2.5, VerdictLabel.PIVOT),  # exactly T_no = 50
            (2.4995, VerdictLabel.NO_GO),  # 49.99
        ],
    )
    def test_threshold_edges(
        self,
        make_request: MakeRequest,
        config: VerdictConfig,
        value: float,
        expected: VerdictLabel,
    ) -> None:
        assert evaluate(make_request(values=uniform(value)), config).verdict is expected

    def test_floor_breach_turns_go_into_pivot(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(values=uniform(4.5, risk=1.4)), config)
        assert v.score >= 70
        assert v.verdict is VerdictLabel.PIVOT
        assert any("risk below the floor" in r for r in v.gate_reasons)

    def test_score_exactly_at_floor_is_not_a_breach(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(values=uniform(4.5, risk=config.thresholds.floor)), config)
        assert v.verdict is VerdictLabel.GO

    def test_floor_does_not_apply_to_learning(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(values=uniform(4.5, learning=1.0)), config)
        assert v.verdict is VerdictLabel.GO

    def test_pivot_names_the_weakest_dimension(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(values=uniform(3.0, competition=2.0)), config)
        assert v.verdict is VerdictLabel.PIVOT
        assert v.weakest_dimension is Dimension.COMPETITION

    def test_confidence_formula(self) -> None:
        confs = dict.fromkeys(Dimension, 0.5)
        assert overall_confidence(confs, n_sources=5) == pytest.approx(0.65)
        assert overall_confidence(confs, n_sources=10) == pytest.approx(0.65)  # capped
        assert overall_confidence(confs, n_sources=0) == pytest.approx(0.35)

    def test_low_confidence_abstains(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        # overall = 0.7 x mean confidence + 0.3 (5 sources): just above and just below the minimum
        edge = (config.min_confidence - 0.3) / 0.7
        low = dict.fromkeys(WORKED_EXAMPLE, edge + 0.01)
        assert evaluate(make_request(confidences=low), config).verdict is not (
            VerdictLabel.INSUFFICIENT_EVIDENCE
        )
        lower = dict.fromkeys(WORKED_EXAMPLE, edge - 0.05)
        v = evaluate(make_request(confidences=lower), config)
        assert v.verdict is VerdictLabel.INSUFFICIENT_EVIDENCE
        assert any("abstains" in r for r in v.gate_reasons)


# ------------------------------------------------------------ challenge penalties


class TestChallenge:
    def _objection(self, dim: str) -> dict[str, object]:
        return {"dimension": dim, "claim": "...", "evidence_ids": ["card_x1#c0"]}

    def test_one_objection_lowers_score_and_confidence(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        req = make_request(accepted_objections=[self._objection("demand_pain")])
        demand = next(s for s in evaluate(req, config).scores if s.dimension == "demand_pain")
        assert demand.score == pytest.approx(3.0)
        assert demand.confidence == pytest.approx(0.7)

    def test_penalty_is_capped_at_one_point(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        req = make_request(accepted_objections=[self._objection("demand_pain")] * 4)
        demand = next(s for s in evaluate(req, config).scores if s.dimension == "demand_pain")
        assert demand.score == pytest.approx(2.5)
        assert demand.confidence == pytest.approx(0.6)

    def test_objection_can_change_the_verdict(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        req = make_request(
            values=uniform(3.5), accepted_objections=[self._objection("feasibility")]
        )
        assert evaluate(req, config).verdict is VerdictLabel.PIVOT


# ---------------------------------------------------------------------- sensitivity


class TestSensitivity:
    def test_clear_go_is_stable(self, make_request: MakeRequest, config: VerdictConfig) -> None:
        v = evaluate(make_request(values=uniform(4.5)), config)
        assert v.verdict is VerdictLabel.GO
        assert v.stability is Stability.STABLE
        assert v.sensitivity.flipped == 0

    def test_clear_no_go_is_stable(self, make_request: MakeRequest, config: VerdictConfig) -> None:
        v = evaluate(make_request(values=uniform(1.0)), config)
        assert v.verdict is VerdictLabel.NO_GO
        assert v.stability is Stability.STABLE

    def test_least_confident_score_shift_can_flip(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        # 3.6 everywhere = 72 (GO). Feasibility (weight 25) is least confident: -1 -> 67.
        v = evaluate(make_request(values=uniform(3.6), confidences={"feasibility": 0.5}), config)
        assert v.verdict is VerdictLabel.GO
        assert v.stability is Stability.BORDERLINE
        assert any("feasibility score -1.0 (least confident)" in f for f in v.sensitivity.flips)

    def test_shifted_weights_always_sum_to_100(self, config: VerdictConfig) -> None:
        for goal_weights in config.weights.values():
            for dim in Dimension:
                for fraction in (0.2, -0.2):
                    shifted = shift_weight(goal_weights, dim, fraction)
                    assert sum(shifted.values()) == pytest.approx(100)


# -------------------------------------------------------------------------- what-if


class TestWhatIf:
    def test_stable_go_needs_no_suggestions(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        assert evaluate(make_request(values=uniform(4.5)), config).what_would_make_go == []

    def test_pivot_gets_suggestions_that_improve_it(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(values=uniform(3.0)), config)
        assert v.verdict is VerdictLabel.PIVOT
        assert 1 <= len(v.what_would_make_go) <= 3
        assert v.what_would_make_go[0].new_verdict is VerdictLabel.GO

    def test_suggestion_matches_applying_it(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        """The predicted score of a suggestion equals the score of actually applying it."""
        req = make_request(values=uniform(3.0))
        best = evaluate(req, config).what_would_make_go[0]
        dim, new_value = best.change.split(" ")[1], float(best.change.split(" ")[5][:-1])
        v2 = apply_what_if(WhatIfRequest(base=req, score_changes={dim: new_value}), config)
        assert v2.score == pytest.approx(best.new_score, abs=0.01)
        assert v2.verdict is best.new_verdict

    def test_too_big_suggests_cutting_scope(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(values=uniform(4.5), estimated_hours=300), config)
        assert v.verdict is VerdictLabel.NO_GO
        assert any("Cut scope by about 60 hours" in c.change for c in v.what_would_make_go)

    def test_missing_evidence_gets_no_made_up_fix(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        v = evaluate(make_request(n_sources=1), config)
        assert v.what_would_make_go == []

    def test_whatif_can_cut_hours_and_remove_blockers(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        base = make_request(
            values=uniform(4.5), estimated_hours=300, risk_blockers=["scrapes logins"]
        )
        v2 = apply_what_if(
            WhatIfRequest(base=base, estimated_hours=200, remove_risk_blockers=True), config
        )
        assert v2.verdict is VerdictLabel.GO

    def test_whatif_requires_a_change(self, make_request: MakeRequest) -> None:
        with pytest.raises(ValueError, match="at least one change"):
            WhatIfRequest(base=make_request())


# ------------------------------------------------------------------- determinism


def test_same_input_gives_same_output(make_request: MakeRequest, config: VerdictConfig) -> None:
    req = make_request(confidences=LOW_CONF_COMPETITION)
    assert evaluate(req, config) == evaluate(req, config)


def test_versions_are_recorded(make_request: MakeRequest, config: VerdictConfig) -> None:
    v = evaluate(make_request(rubrics_version="r5"), config)
    assert v.versions.engine == "m11@v1"
    assert v.versions.rubrics == "r5"
    assert v.versions.profile_weights == config.version


# --------------------------------------------- the profile changes the verdict (U1)


class TestProfileChangesTheVerdict:
    """The same idea and scores, judged for two different saved profiles."""

    def test_goal_changes_the_weights_and_the_verdict(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        # strong to build and learn from, weak market: fine for a course, not for a startup
        values = {
            "demand_pain": 2.5,
            "competition": 2.0,
            "differentiation": 3.0,
            "feasibility": 4.5,
            "risk": 4.5,
            "learning": 4.5,
        }
        course = evaluate(make_request(values=values, goal="course_project"), config)
        startup = evaluate(make_request(values=values, goal="startup"), config)
        assert course.score == pytest.approx(76.5)  # (25+20+45+157.5+45+90) / 5
        assert startup.score == pytest.approx(64.0)  # (62.5+40+60+67.5+67.5+22.5) / 5
        assert (course.verdict, startup.verdict) == (VerdictLabel.GO, VerdictLabel.PIVOT)

    def test_fewer_hours_make_the_same_idea_too_big(
        self, make_request: MakeRequest, config: VerdictConfig
    ) -> None:
        roomy = evaluate(make_request(hours_per_week=10, weeks=12, team_size=2), config)
        tight = evaluate(make_request(hours_per_week=2, weeks=12, team_size=1), config)
        assert roomy.verdict is not VerdictLabel.NO_GO  # 240 hours available for 100 needed
        assert tight.verdict is VerdictLabel.NO_GO  # 24 hours available
        assert any(r.startswith("Feasibility") for r in tight.gate_reasons)
