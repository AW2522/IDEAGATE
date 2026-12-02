"""Verdict rules (Project Description, Section 5).

Pipeline for one request:
  1. Apply accepted Skeptic objections (score and confidence penalties).
  2. Hard gates in order: evidence, feasibility, risk, duplicate. The first failure decides.
  3. Weighted score (0-100) from the goal's weights.
  4. Overall confidence; below the minimum the engine abstains (INSUFFICIENT_EVIDENCE).
  5. Thresholds and floor: GO / PIVOT / NO-GO.
  6. Sensitivity: weights +/-20 % and the least confident score +/-1. Any flip = BORDERLINE.
  7. What would make this GO: smallest single changes that improve the verdict.

Every function here is pure: the same input always gives the same output.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace
from statistics import mean

from ideagate_common.schemas import (
    Dimension,
    DimensionScore,
    Gates,
    GateStatus,
    Sensitivity,
    Stability,
    Verdict,
    VerdictLabel,
    VerdictRequest,
    Versions,
    WhatIfChange,
    WhatIfRequest,
)

from .config import VerdictConfig

ENGINE_VERSION = "m11@v1"

# The floor applies to the first five dimensions, not to learning value (Section 5.3).
FLOOR_DIMENSIONS = tuple(d for d in Dimension if d is not Dimension.LEARNING)

# Guards threshold comparisons against floating-point noise (e.g. 69.99999999 vs 70).
_EPS = 1e-9

# Suggestions shown in "what would make this GO", one per dimension.
_HINTS: dict[Dimension, str] = {
    Dimension.DEMAND_PAIN: "target a segment with stronger, recurring evidence of the problem",
    Dimension.COMPETITION: "narrow to a less crowded segment",
    Dimension.DIFFERENTIATION: "add the feature existing products are missing",
    Dimension.FEASIBILITY: "cut scope so it fits your hours and skills",
    Dimension.RISK: "remove the legal, privacy or platform dependency",
    Dimension.LEARNING: "use skills you want to learn and that show well on a CV",
}

Weights = dict[Dimension, float]


@dataclass(frozen=True)
class Case:
    """The facts one decision is made from. Sensitivity and what-if vary copies of it."""

    values: dict[Dimension, float]
    confidences: dict[Dimension, float]
    abstained: frozenset[Dimension]
    n_sources: int
    n_platforms: int
    estimated_hours: float
    available_hours: float
    risk_blockers: tuple[str, ...]
    duplicate_of: str | None


@dataclass(frozen=True)
class Outcome:
    label: VerdictLabel
    score: float
    confidence: float
    gates: Gates
    reasons: list[str] = field(default_factory=list)
    weakest: Dimension | None = None


# ------------------------------------------------------------------ building blocks


def weighted_score(values: dict[Dimension, float], weights: Weights) -> float:
    """Sum of weight x score, scaled to 0-100 (weights sum to 100, scores are 0-5)."""
    return sum(weights[d] * values[d] for d in Dimension) / 5


def overall_confidence(confidences: dict[Dimension, float], n_sources: int) -> float:
    """0.7 x mean dimension confidence + 0.3 x min(1, sources / 5)."""
    return 0.7 * mean(confidences.values()) + 0.3 * min(1.0, n_sources / 5)


def shift_weight(weights: Weights, dim: Dimension, fraction: float) -> Weights:
    """Move one weight by `fraction` (e.g. -0.2) and share the difference among the
    others in proportion to their size, so the total stays 100."""
    delta = weights[dim] * fraction
    others_total = sum(w for d, w in weights.items() if d is not dim)
    if others_total == 0:
        return dict(weights)
    return {
        d: (w + delta if d is dim else w - delta * w / others_total) for d, w in weights.items()
    }


def weakest_dimension(values: dict[Dimension, float], weights: Weights) -> Dimension:
    """Lowest score; ties go to the dimension with the larger weight (it matters more)."""
    dims: list[Dimension] = list(Dimension)
    return min(dims, key=lambda d: (values[d], -weights[d]))


def apply_objections(
    scores: list[DimensionScore], request: VerdictRequest, config: VerdictConfig
) -> list[DimensionScore]:
    """Each accepted objection lowers its dimension's score by 0.5 and confidence by 0.1.
    At most max_penalty / penalty_per_objection objections count per dimension."""
    rules = config.challenge
    max_count = int(round(rules.max_penalty / rules.penalty_per_objection))
    counts = Counter(o.dimension for o in request.accepted_objections)
    adjusted = []
    for s in scores:
        n = min(counts.get(s.dimension, 0), max_count)
        if n == 0 or s.abstained:
            adjusted.append(s)
            continue
        adjusted.append(
            s.model_copy(
                update={
                    "score": max(0.0, s.score - n * rules.penalty_per_objection),
                    "confidence": max(0.0, s.confidence - n * rules.confidence_penalty),
                }
            )
        )
    return adjusted


# ------------------------------------------------------------------------ decision


def decide(case: Case, weights: Weights, config: VerdictConfig) -> Outcome:
    """Gates, score, confidence and thresholds: the core decision (Figure 4)."""
    reasons: list[str] = []
    gate_cfg = config.evidence_gate

    evidence_ok = (
        case.n_sources >= gate_cfg.min_sources
        and case.n_platforms >= gate_cfg.min_platforms
        and not case.abstained
    )
    if case.n_sources < gate_cfg.min_sources or case.n_platforms < gate_cfg.min_platforms:
        reasons.append(
            f"Evidence: {case.n_sources} independent source(s) on {case.n_platforms} "
            f"platform(s); need at least {gate_cfg.min_sources} on {gate_cfg.min_platforms}."
        )
    if case.abstained:
        missing = ", ".join(sorted(d.value for d in case.abstained))
        reasons.append(f"Evidence: no evidence found for {missing}.")

    feasibility_ok = case.estimated_hours <= case.available_hours + _EPS
    if not feasibility_ok:
        gap = case.estimated_hours - case.available_hours
        reasons.append(
            f"Feasibility: needs about {case.estimated_hours:.0f} hours but the team has "
            f"{case.available_hours:.0f} (gap {gap:.0f} hours)."
        )

    risk_ok = not case.risk_blockers
    if not risk_ok:
        reasons.append("Risk: blocker - " + "; ".join(case.risk_blockers) + ".")

    min_diff = config.duplicate_gate.min_differentiation_to_pass
    duplicate_ok = (
        case.duplicate_of is None or case.values[Dimension.DIFFERENTIATION] >= min_diff - _EPS
    )
    if not duplicate_ok:
        reasons.append(
            f"Duplicate: '{case.duplicate_of}' already offers the same core features to the "
            f"same users, and differentiation is below {min_diff}."
        )

    gates = Gates(
        evidence=GateStatus.PASS if evidence_ok else GateStatus.FAIL,
        feasibility=GateStatus.PASS if feasibility_ok else GateStatus.FAIL,
        risk=GateStatus.PASS if risk_ok else GateStatus.FAIL,
        duplicate=GateStatus.PASS if duplicate_ok else GateStatus.FAIL,
    )
    score = weighted_score(case.values, weights)
    confidence = overall_confidence(case.confidences, case.n_sources)
    weakest = weakest_dimension(case.values, weights)

    def outcome(label: VerdictLabel) -> Outcome:
        return Outcome(label, score, confidence, gates, reasons, weakest)

    # Gates are checked first, in order; the first failure decides the verdict.
    if not evidence_ok:
        return outcome(VerdictLabel.INSUFFICIENT_EVIDENCE)
    if not (feasibility_ok and risk_ok and duplicate_ok):
        return outcome(VerdictLabel.NO_GO)

    if confidence < config.min_confidence - _EPS:
        reasons.append(
            f"Confidence: overall confidence {confidence:.2f} is below "
            f"{config.min_confidence}; the engine abstains instead of guessing."
        )
        return outcome(VerdictLabel.INSUFFICIENT_EVIDENCE)

    t = config.thresholds
    breaches = [d for d in FLOOR_DIMENSIONS if case.values[d] < t.floor - _EPS]
    if score >= t.T_go - _EPS and not breaches:
        return outcome(VerdictLabel.GO)
    if score >= t.T_no - _EPS:
        if breaches:
            names = ", ".join(d.value for d in breaches)
            reasons.append(f"Floor: {names} below the floor of {t.floor}.")
        reasons.append(f"Weakest dimension: {weakest.value}.")
        return outcome(VerdictLabel.PIVOT)
    reasons.append(f"Score {score:.1f} is below T_no = {t.T_no}.")
    return outcome(VerdictLabel.NO_GO)


# --------------------------------------------------------------------- sensitivity


def least_confident(case: Case) -> Dimension:
    candidates = [d for d in Dimension if d not in case.abstained] or list(Dimension)
    return min(candidates, key=lambda d: case.confidences[d])


def sensitivity(
    case: Case, weights: Weights, config: VerdictConfig, base: VerdictLabel
) -> Sensitivity:
    """Re-decide with each weight +/- weight_shift and the least confident score
    +/- score_shift. Records every run that changes the verdict."""
    rules = config.sensitivity
    runs = 0
    flips: list[str] = []

    for dim in Dimension:
        for sign in (+1, -1):
            runs += 1
            shifted = shift_weight(weights, dim, sign * rules.weight_shift)
            out = decide(case, shifted, config)
            if out.label is not base:
                flips.append(
                    f"{dim.value} weight {sign * rules.weight_shift:+.0%} -> "
                    f"{out.label.value} ({out.score:.1f})"
                )

    dim = least_confident(case)
    for sign in (+1, -1):
        runs += 1
        new_value = min(5.0, max(0.0, case.values[dim] + sign * rules.score_shift))
        moved = replace(case, values={**case.values, dim: new_value})
        out = decide(moved, weights, config)
        if out.label is not base:
            flips.append(
                f"{dim.value} score {sign * rules.score_shift:+.1f} (least confident) -> "
                f"{out.label.value} ({out.score:.1f})"
            )

    return Sensitivity(runs=runs, flipped=len(flips), flips=flips)


# ------------------------------------------------------------------------- what-if


def _rank(label: VerdictLabel, stable: bool) -> int:
    """Order of verdicts from worst to best, used to say whether a change helps."""
    order = {
        VerdictLabel.INSUFFICIENT_EVIDENCE: 0,
        VerdictLabel.NO_GO: 1,
        VerdictLabel.PIVOT: 2,
        VerdictLabel.GO: 3,
    }
    return order[label] * 2 + (1 if stable else 0)


def _evaluate(case: Case, weights: Weights, config: VerdictConfig) -> tuple[Outcome, bool]:
    out = decide(case, weights, config)
    return out, sensitivity(case, weights, config, out.label).flipped == 0


def what_would_make_go(
    case: Case, weights: Weights, config: VerdictConfig, limit: int = 3
) -> list[WhatIfChange]:
    """Smallest single changes that improve the verdict, best result first.

    Candidates: raising one dimension in steps of 0.5, cutting scope to the available
    hours, removing risk blockers. Score evidence gaps cannot be fixed by a what-if:
    they need more evidence, so no change is proposed for them.
    """
    base_out, base_stable = _evaluate(case, weights, config)
    base_rank = _rank(base_out.label, base_stable)
    if base_out.label is VerdictLabel.GO and base_stable:
        return []

    # (rank achieved, size of change, change)
    found: list[tuple[int, float, WhatIfChange]] = []

    for dim in Dimension:
        current = case.values[dim]
        best: tuple[int, float, WhatIfChange] | None = None
        step = current + 0.5
        while step <= 5.0 + _EPS:
            new_value = min(step, 5.0)
            out, stable = _evaluate(
                replace(case, values={**case.values, dim: new_value}), weights, config
            )
            rank = _rank(out.label, stable)
            if rank > base_rank and (best is None or rank > best[0]):
                change = WhatIfChange(
                    change=(f"Raise {dim.value} from {current:g} to {new_value:g}: {_HINTS[dim]}"),
                    new_score=round(out.score, 2),
                    new_verdict=out.label,
                )
                best = (rank, new_value - current, change)
                if out.label is VerdictLabel.GO and stable:
                    break  # smallest step that reaches a stable GO
            step += 0.5
        if best:
            found.append(best)

    if case.estimated_hours > case.available_hours:
        out, stable = _evaluate(
            replace(case, estimated_hours=case.available_hours), weights, config
        )
        if _rank(out.label, stable) > base_rank:
            cut = case.estimated_hours - case.available_hours
            found.append(
                (
                    _rank(out.label, stable),
                    0.0,
                    WhatIfChange(
                        change=(
                            f"Cut scope by about {cut:.0f} hours to fit the "
                            f"{case.available_hours:.0f} hours available"
                        ),
                        new_score=round(out.score, 2),
                        new_verdict=out.label,
                    ),
                )
            )

    if case.risk_blockers:
        out, stable = _evaluate(replace(case, risk_blockers=()), weights, config)
        if _rank(out.label, stable) > base_rank:
            found.append(
                (
                    _rank(out.label, stable),
                    0.0,
                    WhatIfChange(
                        change="Remove the blocker: " + "; ".join(case.risk_blockers),
                        new_score=round(out.score, 2),
                        new_verdict=out.label,
                    ),
                )
            )

    # Best verdict first, then the smallest change, then the higher score.
    found.sort(key=lambda f: (-f[0], f[1], -f[2].new_score))
    return [f[2] for f in found[:limit]]


# ---------------------------------------------------------------------- public API


def _case_from(request: VerdictRequest, scores: list[DimensionScore]) -> Case:
    by_dim = {s.dimension: s for s in scores}
    return Case(
        values={d: by_dim[d].score for d in Dimension},
        confidences={d: by_dim[d].confidence for d in Dimension},
        abstained=frozenset(d for d in Dimension if by_dim[d].abstained),
        n_sources=request.n_sources,
        n_platforms=request.n_platforms,
        estimated_hours=request.estimated_hours,
        available_hours=request.profile.total_hours,
        risk_blockers=tuple(request.risk_blockers),
        duplicate_of=request.duplicate_of,
    )


def evaluate(request: VerdictRequest, config: VerdictConfig) -> Verdict:
    """Produce the full verdict card data for one request."""
    weights: Weights = dict(config.weights[request.profile.goal])
    scores = apply_objections(request.scores, request, config)
    case = _case_from(request, scores)

    out = decide(case, weights, config)
    sens = sensitivity(case, weights, config, out.label)
    stable = sens.flipped == 0

    return Verdict(
        idea_id=request.idea_id,
        version=request.version,
        run_id=request.run_id,
        verdict=out.label,
        stability=Stability.STABLE if stable else Stability.BORDERLINE,
        score=round(out.score, 2),
        confidence=round(out.confidence, 3),
        gates=out.gates,
        gate_reasons=out.reasons,
        weights=weights,
        thresholds=config.thresholds,
        scores=sorted(scores, key=lambda s: list(Dimension).index(s.dimension)),
        weakest_dimension=out.weakest,
        what_would_make_go=what_would_make_go(case, weights, config),
        sensitivity=sens,
        versions=Versions(
            engine=ENGINE_VERSION,
            rubrics=request.rubrics_version,
            profile_weights=config.version,
        ),
    )


def apply_what_if(request: WhatIfRequest, config: VerdictConfig) -> Verdict:
    """Apply the change to the base request and evaluate it as the next version."""
    base = request.base
    scores = [
        s.model_copy(update={"score": request.score_changes[s.dimension]})
        if s.dimension in request.score_changes
        else s
        for s in base.scores
    ]
    changed = base.model_copy(
        update={
            "version": base.version + 1,
            "scores": scores,
            "estimated_hours": (
                request.estimated_hours
                if request.estimated_hours is not None
                else base.estimated_hours
            ),
            "risk_blockers": [] if request.remove_risk_blockers else base.risk_blockers,
        }
    )
    return evaluate(changed, config)
