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


def compute(
    dimension: Dimension,
    idea: str,
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    niche: NicheSignal,
) -> dict[str, float]:
    """The rubric's features for one dimension, always including `feature_score`."""
    n_evidence = len(evidence)
    n_sources = len({e.card_id for e in evidence})
    n_platforms = len({e.source for e in evidence})
    skills = {s.lower() for s in profile.skills}
    idea_tech = set(_mentions(idea, TECH_WORDS))
    f: dict[str, float] = {"n_evidence": n_evidence}

    if dimension is Dimension.DEMAND_PAIN:
        complaints = sum(1 for e in evidence if _mentions(e.quote, PAIN_WORDS))
        base = {0: 0.0, 1: 1.0, 2: 2.5, 3: 2.5, 4: 3.5}.get(n_sources, 4.0)
        bonus = 0.5 * (n_platforms >= 2) + 0.5 * (niche.growth > 0.1) + 0.5 * (complaints >= 2)
        f |= {"n_sources": n_sources, "n_platforms": n_platforms,
              "complaint_count": complaints, "trend_growth": round(niche.growth, 3),
              "feature_score": _clamp(base + bonus if n_sources else 0)}  # fmt: skip
    elif dimension is Dimension.COMPETITION:
        score = 5 - min(4.0, n_sources / 2.5) - 1.0 * niche.saturated
        f |= {"n_similar": n_sources, "niche_size": niche.size,
              "niche_saturated": float(niche.saturated),
              "feature_score": _clamp(score)}  # fmt: skip
    elif dimension is Dimension.DIFFERENTIATION:
        max_overlap = max((_overlap(idea, e.quote) for e in evidence), default=0.0)
        f |= {"max_overlap": round(max_overlap, 3), "n_similar": n_sources,
              "feature_score": _clamp(1 + 4 * (1 - min(1.0, max_overlap * 2)))}  # fmt: skip
    elif dimension is Dimension.FEASIBILITY:
        hours = profile.total_hours
        needs_gpu = bool(_mentions(idea, GPU_WORDS))
        compute_ok = not (needs_gpu and profile.compute is Compute.LAPTOP)
        overlap = len(idea_tech & skills) / len(idea_tech) if idea_tech else 0.5
        base = 4.0 if hours >= 300 else 3.0 if hours >= 150 else 2.0
        score = base + (overlap >= 0.5) - (not compute_ok)
        f |= {"total_hours": hours, "skill_overlap": round(overlap, 2),
              "needs_gpu": float(needs_gpu), "compute_ok": float(compute_ok),
              "feature_score": _clamp(score)}  # fmt: skip
    elif dimension is Dimension.RISK:
        flags = [k for k, terms in RISK_TERMS.items() if _mentions(idea, terms)]
        regulated = len(REGULATED.intersection(flags))
        f |= {"risk_flags": len(flags), "handles_personal_data": float("personal_data" in flags),
              "regulated_domain": float(regulated > 0),
              "feature_score": _clamp(5 - len(flags) - 0.5 * regulated)}  # fmt: skip
    else:  # LEARNING
        new = idea_tech - skills
        overlap = len(idea_tech & skills) / len(idea_tech) if idea_tech else 0.0
        fits_goal = profile.goal in (Goal.PORTFOLIO, Goal.COURSE_PROJECT)
        f |= {"new_skills": len(new), "skill_overlap": round(overlap, 2),
              "goal_portfolio": float(fits_goal),
              "feature_score": _clamp(2.5 + 0.75 * min(2, len(new)) + 0.5 * fits_goal)}  # fmt: skip
    return f
