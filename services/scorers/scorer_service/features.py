"""Computed features: the part of each score that is plain code, not model judgment.

Each dimension gets a few numbers from the evidence, the student profile and the
idea's niche (M7), plus a `feature_score` (0-5) built from them by fixed rules. The
final score blends this with the model's score (scoring.py), so a model cannot push a
score far from what the data shows, and the numbers are recorded on the score.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ideagate_common.schemas import Compute, Dimension, EvidenceItem, Goal, StudentProfile

WORD = re.compile(r"[a-z][a-z0-9+#.]*")

PAIN_WORDS = (
    "slow", "expensive", "hard", "manual", "hate", "broken", "wish", "frustrat", "pain",
    "problem", "tedious", "annoying", "struggl", "waste", "difficult", "missing", "need",
)  # fmt: skip
GPU_WORDS = ("train", "training", "fine-tune", "gpu", "llm", "diffusion", "vision", "model")
RISK_TERMS: dict[str, tuple[str, ...]] = {
    "health": ("health", "medical", "patient", "clinic", "symptom", "doctor", "therapy"),
    "finance": ("payment", "bank", "loan", "invest", "trading", "crypto", "insurance", "tax"),
    "children": ("child", "children", "kids", "minor", "school pupils"),
    "personal_data": ("location", "biometric", "face", "personal data", "contacts", "tracking"),
    "scraping": ("scrape", "scraping", "crawler", "linkedin", "instagram"),
    "legal": ("legal advice", "lawyer", "contract review", "immigration"),
}
REGULATED = {"health", "finance", "children", "legal"}
TECH_WORDS = (
    "python", "javascript", "typescript", "react", "vue", "angular", "node", "django",
    "fastapi", "flask", "java", "kotlin", "swift", "flutter", "android", "ios", "sql",
    "postgres", "mongodb", "docker", "kubernetes", "aws", "ml", "machine learning", "nlp",
    "llm", "rag", "computer vision", "pytorch", "tensorflow", "blockchain", "iot",
    "arduino", "embedded", "unity", "websocket", "graphql", "rust", "go", "c++",
)  # fmt: skip


@dataclass(frozen=True)
class NicheSignal:
    """The idea's best-matching niche from M7 (weight = share of similar cards in it)."""

    growth: float = 0.0
    size: int = 0
    saturated: bool = False
    rising: bool = False


def _clamp(value: float) -> float:
    return round(max(0.0, min(5.0, value)), 2)


def _words(text: str) -> set[str]:
    return set(WORD.findall(text.lower()))


def _mentions(text: str, terms: tuple[str, ...]) -> list[str]:
    low = f" {text.lower()} "
    return [t for t in terms if (f" {t}" in low if " " in t or len(t) <= 3 else t in low)]


def _overlap(a: str, b: str) -> float:
    wa, wb = _words(a), _words(b)
    return len(wa & wb) / len(wa | wb) if wa and wb else 0.0


class _Ctx:
    """What every dimension's features are computed from."""

    def __init__(self, idea: str, profile: StudentProfile, evidence: list[EvidenceItem],
                 niche: NicheSignal) -> None:  # fmt: skip
        self.idea = idea
        self.profile = profile
        self.evidence = evidence
        self.niche = niche
        self.n_sources = len({e.card_id for e in evidence})
        self.n_platforms = len({e.source for e in evidence})
        self.skills = {s.lower() for s in profile.skills}
        self.idea_tech = set(_mentions(idea, TECH_WORDS))


def _demand(c: _Ctx) -> dict[str, float]:
    complaints = sum(1 for e in c.evidence if _mentions(e.quote, PAIN_WORDS))
    base = {0: 0.0, 1: 1.0, 2: 2.5, 3: 2.5, 4: 3.5}.get(c.n_sources, 4.0)
    bonus = 0.5 * (c.n_platforms >= 2) + 0.5 * (c.niche.growth > 0.1) + 0.5 * (complaints >= 2)
    return {"n_sources": c.n_sources, "n_platforms": c.n_platforms,
            "complaint_count": complaints, "trend_growth": round(c.niche.growth, 3),
            "feature_score": _clamp(base + bonus if c.n_sources else 0)}  # fmt: skip


def _competition(c: _Ctx) -> dict[str, float]:
    score = 5 - min(4.0, c.n_sources / 2.5) - 1.0 * c.niche.saturated
    return {"n_similar": c.n_sources, "niche_size": c.niche.size,
            "niche_saturated": float(c.niche.saturated),
            "feature_score": _clamp(score)}  # fmt: skip


def _differentiation(c: _Ctx) -> dict[str, float]:
    max_overlap = max((_overlap(c.idea, e.quote) for e in c.evidence), default=0.0)
    return {"max_overlap": round(max_overlap, 3), "n_similar": c.n_sources,
            "feature_score": _clamp(1 + 4 * (1 - min(1.0, max_overlap * 2)))}  # fmt: skip


def _hours_base(hours: float) -> float:
    if hours >= 300:
        return 4.0
    if hours >= 150:
        return 3.0
    return 2.0


def _feasibility(c: _Ctx) -> dict[str, float]:
    hours = c.profile.total_hours
    needs_gpu = bool(_mentions(c.idea, GPU_WORDS))
    compute_ok = not (needs_gpu and c.profile.compute is Compute.LAPTOP)
    overlap = len(c.idea_tech & c.skills) / len(c.idea_tech) if c.idea_tech else 0.5
    score = _hours_base(hours) + (overlap >= 0.5) - (not compute_ok)
    return {"total_hours": hours, "skill_overlap": round(overlap, 2),
            "needs_gpu": float(needs_gpu), "compute_ok": float(compute_ok),
            "feature_score": _clamp(score)}  # fmt: skip


def _risk(c: _Ctx) -> dict[str, float]:
    flags = [k for k, terms in RISK_TERMS.items() if _mentions(c.idea, terms)]
    regulated = len(REGULATED.intersection(flags))
    return {"risk_flags": len(flags), "handles_personal_data": float("personal_data" in flags),
            "regulated_domain": float(regulated > 0),
            "feature_score": _clamp(5 - len(flags) - 0.5 * regulated)}  # fmt: skip


def _learning(c: _Ctx) -> dict[str, float]:
    new = c.idea_tech - c.skills
    overlap = len(c.idea_tech & c.skills) / len(c.idea_tech) if c.idea_tech else 0.0
    fits_goal = c.profile.goal in (Goal.PORTFOLIO, Goal.COURSE_PROJECT)
    return {"new_skills": len(new), "skill_overlap": round(overlap, 2),
            "goal_portfolio": float(fits_goal),
            "feature_score": _clamp(2.5 + 0.75 * min(2, len(new)) + 0.5 * fits_goal)}  # fmt: skip


_BY_DIMENSION = {
    Dimension.DEMAND_PAIN: _demand,
    Dimension.COMPETITION: _competition,
    Dimension.DIFFERENTIATION: _differentiation,
    Dimension.FEASIBILITY: _feasibility,
    Dimension.RISK: _risk,
    Dimension.LEARNING: _learning,
}


def compute(
    dimension: Dimension,
    idea: str,
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    niche: NicheSignal,
) -> dict[str, float]:
    """The rubric's features for one dimension, always including `feature_score`."""
    ctx = _Ctx(idea, profile, evidence, niche)
    return {"n_evidence": len(evidence)} | _BY_DIMENSION[dimension](ctx)
