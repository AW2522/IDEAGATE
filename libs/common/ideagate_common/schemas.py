"""Data contracts shared by every module (Project Guide, Section 2).

Each schema is defined once here. Services validate every input and output
against these models, and `export_schemas.py` writes them to JSON Schema files
in `schemas/` so the contracts are visible in the repository.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    """Base model: reject unknown fields so typos in payloads fail loudly."""

    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- enums


class Dimension(StrEnum):
    DEMAND_PAIN = "demand_pain"
    COMPETITION = "competition"
    DIFFERENTIATION = "differentiation"
    FEASIBILITY = "feasibility"
    RISK = "risk"
    LEARNING = "learning"


class Goal(StrEnum):
    STARTUP = "startup"
    PORTFOLIO = "portfolio"
    COURSE_PROJECT = "course_project"


class Compute(StrEnum):
    LAPTOP = "laptop"
    FREE_GPU = "free_gpu"
    PAID = "paid"


class VerdictLabel(StrEnum):
    GO = "GO"
    PIVOT = "PIVOT"
    NO_GO = "NO-GO"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class Stability(StrEnum):
    STABLE = "STABLE"
    BORDERLINE = "BORDERLINE"


class GateStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"


# --------------------------------------------------------------- 2.1 card, profile


class IdeaCard(Strict):
    """One product / startup / project collected from a public source (M6)."""

    id: str = Field(pattern=r"^card_[A-Za-z0-9]+$")
    name: str = Field(min_length=1, max_length=200)
    summary: str = Field(max_length=500)
    problem: str = ""
    customer: str = ""
    niche_tags: list[str] = Field(default_factory=list)
    stage: str = "unknown"
    funding_usd: int | None = Field(default=None, ge=0)
    source: str
    url: str
    published_at: date | None = None
    fetched_at: date
    text: str = Field(description="Cleaned text used for embeddings")


class ProfileFields(Strict):
    """The profile a student edits. The gateway adds user_id from the login token."""

    skills: list[str] = Field(default_factory=list)
    hours_per_week: float = Field(gt=0, le=80)
    weeks_available: int = Field(gt=0, le=104)
    team_size: int = Field(ge=1, le=10)
    compute: Compute = Compute.LAPTOP
    goal: Goal
    interests: list[str] = Field(default_factory=list)


class StudentProfile(ProfileFields):
    """What the verdict is personalised to (M2)."""

    user_id: str

    @property
    def total_hours(self) -> float:
        """Total person-hours the team can spend on the project."""
        return self.hours_per_week * self.weeks_available * self.team_size


# ------------------------------------------------------- 2.2 evidence, dimension


class EvidenceItem(Strict):
    """A citable piece of text retrieved from the knowledge base (M6)."""

    evidence_id: str = Field(pattern=r"^card_[A-Za-z0-9]+#c\d+$")
    card_id: str
    quote: str
    source: str
    url: str
    retrieved_at: datetime


class DimensionScore(Strict):
    """One scorer's output for one dimension (M9 using M10)."""

    dimension: Dimension
    score: float = Field(ge=0, le=5)
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str] = Field(default_factory=list)
    features: dict[str, float] = Field(default_factory=dict)
    reason: str = ""
    rubric_version: str
    model: str
    abstained: bool = False

    @model_validator(mode="after")
    def evidence_required_unless_abstained(self) -> DimensionScore:
        # Project rule (M9): every score cites evidence ids, otherwise the scorer abstains.
        if not self.abstained and not self.evidence_ids:
            raise ValueError("a score must cite evidence ids, otherwise the scorer abstains")
        return self


# ------------------------------------------------------- verdict engine input


class Objection(Strict):
    """A Skeptic objection that the Critic (M12) accepted as evidence-backed."""

    dimension: Dimension
    claim: str
    evidence_ids: list[str] = Field(min_length=1)


class VerdictRequest(Strict):
    """Everything the Verdict Engine (M11) needs. Produced by the Orchestrator (M3)."""

    idea_id: str
    version: int = Field(default=1, ge=1)
    run_id: str
    profile: StudentProfile
    scores: list[DimensionScore]
    n_sources: int = Field(ge=0, description="Independent sources behind the evidence")
    n_platforms: int = Field(ge=0, description="Distinct platforms behind the evidence")
    estimated_hours: float = Field(ge=0, description="Estimated build effort in person-hours")
    risk_blockers: list[str] = Field(default_factory=list)
    duplicate_of: str | None = Field(
        default=None, description="Existing product with the same core features for the same user"
    )
    accepted_objections: list[Objection] = Field(default_factory=list)
    rubrics_version: str = "r1"

    @model_validator(mode="after")
    def exactly_six_dimensions(self) -> VerdictRequest:
        dims = [s.dimension for s in self.scores]
        if sorted(dims) != sorted(Dimension):
            raise ValueError("scores must contain each of the six dimensions exactly once")
        return self


class WhatIfRequest(Strict):
    """Apply a hypothetical change to a verdict request and get the next version."""

    base: VerdictRequest
    score_changes: dict[Dimension, float] = Field(default_factory=dict)
    estimated_hours: float | None = Field(default=None, ge=0)
    remove_risk_blockers: bool = False

    @model_validator(mode="after")
    def valid_change(self) -> WhatIfRequest:
        if any(not 0 <= v <= 5 for v in self.score_changes.values()):
            raise ValueError("changed scores must be between 0 and 5")
        if (
            not self.score_changes
            and self.estimated_hours is None
            and not self.remove_risk_blockers
        ):
            raise ValueError("a what-if needs at least one change")
        return self


# ------------------------------------------------------------ 2.3 verdict, trace


class Gates(Strict):
    evidence: GateStatus
    feasibility: GateStatus
    risk: GateStatus
    duplicate: GateStatus


class Thresholds(Strict):
    T_go: float = 70
    T_no: float = 50
    floor: float = 1.5


class WhatIfChange(Strict):
    change: str
    new_score: float
    new_verdict: VerdictLabel


class Sensitivity(Strict):
    runs: int = Field(ge=0)
    flipped: int = Field(ge=0)
    flips: list[str] = Field(default_factory=list, description="What flipped the verdict")


class Versions(Strict):
    engine: str
    rubrics: str
    profile_weights: str


class Verdict(Strict):
    """Output of the Verdict Engine (M11). Only M11 produces this."""

    idea_id: str
    version: int = Field(ge=1)
    run_id: str
    verdict: VerdictLabel
    stability: Stability
    score: float = Field(ge=0, le=100)
    confidence: float = Field(ge=0, le=1)
    gates: Gates
    gate_reasons: list[str] = Field(default_factory=list)
    weights: dict[Dimension, float]
    thresholds: Thresholds
    scores: list[DimensionScore]
    weakest_dimension: Dimension | None = None
    what_would_make_go: list[WhatIfChange] = Field(default_factory=list)
    sensitivity: Sensitivity
    versions: Versions


class TraceRecord(Strict):
    """One step of one run, written to M13 for every agent/tool/model step."""

    run_id: str
    step_id: int = Field(ge=0)
    parent_step: int | None = None
    agent: str
    kind: Literal["tool_call", "llm_call", "decision"]
    tool: str | None = None
    input: str = ""
    output: str = ""
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    retries: int = Field(default=0, ge=0)
    model: str | None = None
    cache_hit: bool = False
    error: str | None = None
    ts: datetime


# ---------------------------------------------------------- M4/M5 source items


class Source(StrEnum):
    HN = "hn"
    GITHUB = "github"
    YC = "yc"


class SourceItem(Strict):
    """One item found by a scout (M4) through the tool layer (M5), already sanitised.
    Ingestion (M6i) turns these into IdeaCards."""

    source: Source
    external_id: str = Field(min_length=1, max_length=128, description="Id at the source")
    title: str = Field(max_length=500)
    summary: str = Field(default="", max_length=5000)
    url: str = Field(max_length=2000)
    published_at: datetime | None = None
    tags: list[str] = Field(default_factory=list)
    metrics: dict[str, float] = Field(
        default_factory=dict, description="Source signals, e.g. points, stars, team_size"
    )
    fetched_at: datetime
    injections_removed: int = Field(
        default=0, ge=0, description="Instructions aimed at models removed by the sanitiser"
    )


# ------------------------------------------------------- M7 niches and gaps


class Trend(StrEnum):
    RISING = "rising"
    FLAT = "flat"
    SATURATED = "saturated"


NICHE_ID = r"^niche_[a-f0-9]{8}$"


class NicheMonth(Strict):
    """One month of a niche's time series."""

    month: date = Field(description="First day of the month")
    launches: int = Field(ge=0, description="Cards published that month (products)")
    mentions: int = Field(ge=0, description="Hacker News points + comments that month")
    share: float = Field(ge=0, le=1, description="Share of that month's launches, per source")


class Niche(Strict):
    """A named cluster of idea cards with its trend (M7)."""

    id: str = Field(pattern=NICHE_ID)
    name: str
    keywords: list[str]
    size: int = Field(ge=0, description="Cards in the niche")
    trend: Trend
    trend_slope: float = Field(description="Change in share per month, relative to its mean")
    growth: float = Field(description="Share growth over the trend window (0.3 = +30%)")


class NicheDetail(Niche):
    """A niche with its monthly series and example cards."""

    months: list[NicheMonth]
    example_cards: list[str] = Field(description="Card ids closest to the niche centre")


class NicheGap(Strict):
    """A niche where demand is high and supply is low, with the evidence that shows it.
    Feeds the idea generator (M8) and the scorers (M9)."""

    niche_id: str = Field(pattern=NICHE_ID)
    niche_name: str
    rank: int = Field(ge=1)
    score: float = Field(description="Demand + growth minus supply, as percentile ranks")
    demand: float = Field(ge=0, le=1, description="Attention per product, percentile rank")
    supply: int = Field(ge=0, description="Products in the niche, last 24 months")
    growth: float
    evidence_ids: list[str] = Field(min_length=1)
    reason: str


class NicheMatch(Strict):
    """How well an idea text fits a niche (share of its top search hits in that niche)."""

    niche: Niche
    weight: float = Field(ge=0, le=1)


# ------------------------------------------------------- M9/M10 scoring


class ScoreRequest(Strict):
    """POST /score on M9 (and later the fine-tuned M10): rubric dimension, idea, evidence."""

    dimension: Dimension
    idea_text: str = Field(min_length=2, max_length=4000)
    profile: StudentProfile
    evidence: list[EvidenceItem] = Field(default_factory=list, max_length=50)


class ScoreResponse(Strict):
    score: DimensionScore
    rubrics_version: str
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    cost_usd: float = Field(ge=0)
    attempts: int = Field(ge=0, description="Model calls made (1 + retry on invalid output)")


class EstimateRequest(Strict):
    idea_text: str = Field(min_length=2, max_length=4000)
    profile: StudentProfile


class EstimateResponse(Strict):
    """Build effort for the feasibility gate (M11), in person-hours."""

    hours: float = Field(ge=0)
    reason: str
    tokens_in: int = Field(ge=0)
    tokens_out: int = Field(ge=0)
    cost_usd: float = Field(ge=0)


class ClarifyRequest(Strict):
    """A new idea and its author's profile, before the idea is validated (U5)."""

    idea_text: str = Field(min_length=2, max_length=5000)
    profile: StudentProfile


class ClarifyChoice(Strict):
    label: str
    adds: str = Field(description="Sentence added to the idea text; empty adds nothing")


class ClarifyQuestion(Strict):
    """A question asked only because its answer changes a computed feature of a score."""

    id: Literal["stack", "data", "own_model"]
    question: str
    why: str
    changes: list[Dimension] = Field(min_length=1)
    prefix: str = Field(description="For a free-text answer: put before it in the idea text")
    choices: list[ClarifyChoice] = Field(
        default_factory=list, description="Empty: the answer is free text"
    )


class ClarifyResponse(Strict):
    questions: list[ClarifyQuestion] = Field(max_length=3)


# ------------------------------------------------------- M12 critic and guardrails


class Claim(Strict):
    """A statement to check, e.g. a Skeptic objection or a scorer's reason."""

    claim: str = Field(min_length=3, max_length=1000)
    evidence_ids: list[str] = Field(default_factory=list, max_length=20)
    dimension: Dimension | None = None


class CheckRequest(Strict):
    """POST /check on M12: claims with evidence ids, and the evidence they may cite."""

    claims: list[Claim] = Field(min_length=1, max_length=20)
    evidence: list[EvidenceItem] = Field(default_factory=list, max_length=50)


class ClaimResult(Strict):
    claim: str
    supported: bool
    reason: str
    method: Literal["rule", "model", "fallback"] = Field(
        description="rule: decided by code; model: judged against the quotes; "
        "fallback: model unavailable, so not supported"
    )
    evidence_ids: list[str] = Field(default_factory=list, description="Ids that back it")


class CheckResponse(Strict):
    results: list[ClaimResult]
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)


class ScreenRequest(Strict):
    """POST /screen on M12 (input rail): text a user typed, before any agent sees it."""

    text: str = Field(min_length=1, max_length=4000)
    kind: Literal["idea", "challenge", "profile"] = "idea"


class ScreenResponse(Strict):
    allowed: bool
    text: str = Field(description="The text to use: personal data redacted")
    reasons: list[str] = Field(default_factory=list)
    redactions: int = Field(default=0, ge=0)


# ------------------------------------------------------- M8 idea generator


class GenerateRequest(Strict):
    """POST /generate on M8: ideas for this student from the M7 gaps, after a debate."""

    profile: StudentProfile
    trends: list[str] = Field(default_factory=list, max_length=30, description="Scout titles")
    count: int = Field(default=3, ge=1, le=5)


class GeneratedIdea(Strict):
    title: str = Field(min_length=3, max_length=200)
    text: str = Field(min_length=10, max_length=2000)
    niche_id: str = Field(pattern=NICHE_ID)
    niche_name: str
    evidence_ids: list[str] = Field(min_length=1, description="Gap evidence the idea answers")
    round: int = Field(ge=1, le=3, description="Debate round in which the idea survived")
    objections_rejected: int = Field(default=0, ge=0)
    objections_accepted: int = Field(default=0, ge=0, description="Accepted but not fatal")


class DebateEvent(Strict):
    """One step of the debate, for the trace and the UI."""

    round: int = Field(ge=1)
    agent: Literal["gap_analyst", "ideator", "skeptic", "critic"]
    idea: str = ""
    outcome: str
    detail: str = ""
    evidence_ids: list[str] = Field(default_factory=list)


class GenerateResponse(Strict):
    ideas: list[GeneratedIdea]
    dropped: int = Field(ge=0, description="Ideas defeated with evidence or failing the rules")
    rounds: int = Field(ge=0)
    log: list[DebateEvent]
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)


# Models exported as JSON Schema files (see export_schemas.py).
EXPORTED_MODELS: dict[str, type[BaseModel]] = {
    "idea_card": IdeaCard,
    "student_profile": StudentProfile,
    "profile_fields": ProfileFields,
    "evidence_item": EvidenceItem,
    "dimension_score": DimensionScore,
    "verdict_request": VerdictRequest,
    "whatif_request": WhatIfRequest,
    "verdict": Verdict,
    "trace_record": TraceRecord,
    "source_item": SourceItem,
    "niche": Niche,
    "niche_detail": NicheDetail,
    "niche_gap": NicheGap,
    "niche_match": NicheMatch,
    "score_request": ScoreRequest,
    "score_response": ScoreResponse,
    "estimate_request": EstimateRequest,
    "estimate_response": EstimateResponse,
    "clarify_request": ClarifyRequest,
    "clarify_response": ClarifyResponse,
    "check_request": CheckRequest,
    "check_response": CheckResponse,
    "screen_request": ScreenRequest,
    "screen_response": ScreenResponse,
    "generate_request": GenerateRequest,
    "generate_response": GenerateResponse,
}
