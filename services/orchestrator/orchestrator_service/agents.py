"""Agents the orchestrator runs, behind one small interface.

The real agents (M4 scouts, M6 retrieval, M7 niche analysis, M8 generator, M9 scorers,
M12 critic) do not exist yet. Until they do, deterministic stubs stand in for them:
the same input always gives the same output, so workflows are testable and later
replayable. Stub output is labelled (model "stub@v0", rubrics "stub-r0") so a stub
verdict can never be mistaken for, or cached as, a real one.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Generic, TypeVar

import httpx

from ideagate_common.schemas import (
    CheckRequest,
    CheckResponse,
    Claim,
    Dimension,
    DimensionScore,
    EstimateRequest,
    EstimateResponse,
    EvidenceItem,
    GenerateRequest,
    GenerateResponse,
    Objection,
    ScoreRequest,
    ScoreResponse,
    ScreenRequest,
    ScreenResponse,
    StudentProfile,
)
from ideagate_common.tracing import StepKind, Usage

STUB_MODEL = "stub@v0"
STUB_RUBRICS = "stub-r0"

C = TypeVar("C")
T = TypeVar("T")


@dataclass(frozen=True)
class AgentOutput(Generic[T]):
    value: T
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    pages: int = 0
    model: str | None = None
    summary: str = ""

    def usage(self) -> Usage:
        return Usage(
            steps=1,
            tokens=self.tokens_in + self.tokens_out,
            cost_usd=self.cost_usd,
            pages=self.pages,
        )


class Agent(ABC, Generic[C, T]):
    """One unit of agent work. `estimate` is what one call is expected to cost; the
    orchestrator checks it against the budget before the step starts."""

    name: str
    kind: StepKind = "llm_call"
    tool: str | None = None
    estimate: Usage = Usage(steps=1)
    timeout_factor: float = 1.0  # x the policy timeout, for agents that chain model calls

    @abstractmethod
    async def run(self, ctx: C) -> AgentOutput[T]: ...


# ------------------------------------------------------------------ contexts


@dataclass
class ValidateContext:
    profile: StudentProfile
    idea_text: str
    evidence: list[EvidenceItem] = field(default_factory=list)
    challenge: Objection | None = None


@dataclass(frozen=True)
class Trend:
    name: str
    source: str
    summary: str


@dataclass(frozen=True)
class IdeaDraft:
    title: str
    text: str
    niche: str = ""
    evidence_ids: tuple[str, ...] = ()


@dataclass
class DiscoverContext:
    profile: StudentProfile
    trends: list[Trend] = field(default_factory=list)
    niches: list[str] = field(default_factory=list)
    run_id: str = ""  # sent to M4 -> M5 as X-Run-Id: the tool layer's run budget


def _seed(*parts: str) -> int:
    """A stable number from text, so stubs are deterministic across runs and machines."""
    digest = hashlib.sha256("|".join(parts).encode()).hexdigest()
    return int(digest[:8], 16)


# ------------------------------------------------------------ validate stubs

STUB_SOURCES = ("hn", "github", "yc", "producthunt", "reddit")


class StubRetriever(Agent[ValidateContext, list[EvidenceItem]]):
    """Stands in for M6 hybrid retrieval."""

    name = "retriever"
    kind: StepKind = "tool_call"
    tool: str | None = "kb.search"
    estimate: Usage = Usage(steps=1, pages=8)

    async def run(self, ctx: ValidateContext) -> AgentOutput[list[EvidenceItem]]:
        seed = _seed(ctx.idea_text)
        count = 3 + seed % 6
        now = datetime.now(UTC)
        items = []
        for i in range(count):
            source = STUB_SOURCES[(seed + i) % len(STUB_SOURCES)]
            card = f"card_{seed:08x}x{i}"
            items.append(
                EvidenceItem(
                    evidence_id=f"{card}#c1",
                    card_id=card,
                    quote=f"[stub] {source} discussion related to: {ctx.idea_text[:80]}",
                    source=source,
                    url=f"https://example.org/{source}/{card}",
                    retrieved_at=now,
                )
            )
        return AgentOutput(
            value=items, pages=count, model=STUB_MODEL, summary=f"{count} evidence items"
        )


class HttpRetriever(Agent[ValidateContext, list[EvidenceItem]]):
    """The real M6 retrieval: hybrid search in the knowledge base for the idea's text.
    The hits are EvidenceItems that later agents must cite by id. Errors raise, so the
    runner retries and traces them like any step."""

    name = "retriever"
    kind: StepKind = "tool_call"
    tool: str | None = "kb.search"
    LIMIT = 10
    estimate: Usage = Usage(steps=1, pages=LIMIT)
    MAX_QUERY_CHARS = 500

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def run(self, ctx: ValidateContext) -> AgentOutput[list[EvidenceItem]]:
        query = " ".join(ctx.idea_text.split())[: self.MAX_QUERY_CHARS]
        response = await self.client.post("/search", json={"query": query, "limit": self.LIMIT})
        response.raise_for_status()
        items = [EvidenceItem.model_validate(h["evidence"]) for h in response.json()["hits"]]
        sources = len({i.source for i in items})
        return AgentOutput(
            value=items,
            pages=len(items),
            summary=f"{len(items)} evidence items from {sources} sources",
        )


class HttpScorer(Agent[ValidateContext, DimensionScore]):
    """The real M9 scorer for one dimension: rubric + computed features + model judgment.
    The service cites retrieved evidence ids or abstains; errors raise, so the runner
    retries them and a scorer that keeps failing abstains (workflows._scores_or_abstain)."""

    kind: StepKind = "llm_call"
    # Measured on compose: ~1,450 tokens per score (prompt with rubric + up to 10 quotes).
    estimate: Usage = Usage(steps=1, tokens=1600, cost_usd=0.0003)
    timeout_factor: float = 4.0  # may wait out the model's per-minute token limit

    def __init__(self, dimension: Dimension, client: httpx.AsyncClient) -> None:
        self.dimension = dimension
        self.name = f"scorer.{dimension.value}"
        self.client = client

    async def run(self, ctx: ValidateContext) -> AgentOutput[DimensionScore]:
        body = ScoreRequest(
            dimension=self.dimension,
            idea_text=ctx.idea_text[:4000],
            profile=ctx.profile,
            evidence=ctx.evidence[:50],
        )
        response = await self.client.post("/score", json=body.model_dump(mode="json"))
        response.raise_for_status()
        out = ScoreResponse.model_validate(response.json())
        s = out.score
        summary = "abstained" if s.abstained else f"score {s.score:.1f}, {len(s.evidence_ids)} ids"
        return AgentOutput(
            s, out.tokens_in, out.tokens_out, out.cost_usd, model=s.model, summary=summary
        )


class HttpEstimator(Agent[ValidateContext, float]):
    """Build effort (person-hours) from M9, for the feasibility gate of M11."""

    name = "estimator"
    estimate: Usage = Usage(steps=1, tokens=500, cost_usd=0.0001)
    timeout_factor: float = 4.0

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def run(self, ctx: ValidateContext) -> AgentOutput[float]:
        body = EstimateRequest(idea_text=ctx.idea_text[:4000], profile=ctx.profile)
        response = await self.client.post("/estimate", json=body.model_dump(mode="json"))
        response.raise_for_status()
        out = EstimateResponse.model_validate(response.json())
        return AgentOutput(
            out.hours, out.tokens_in, out.tokens_out, out.cost_usd, summary=f"{out.hours:.0f} hours"
        )


class StubScorer(Agent[ValidateContext, DimensionScore]):
    """Stands in for one M9 scorer. Cites evidence, or abstains when there is none."""

    kind: StepKind = "llm_call"
    estimate: Usage = Usage(steps=1, tokens=900)

    def __init__(self, dimension: Dimension) -> None:
        self.dimension = dimension
        self.name = f"scorer.{dimension.value}"

    async def run(self, ctx: ValidateContext) -> AgentOutput[DimensionScore]:
        tokens_in = 600 + len(ctx.idea_text) // 4
        if not ctx.evidence:
            score = DimensionScore(
                dimension=self.dimension,
                score=0,
                confidence=0,
                reason="no evidence retrieved",
                rubric_version=STUB_RUBRICS,
                model=STUB_MODEL,
                abstained=True,
            )
            return AgentOutput(score, tokens_in, 20, model=STUB_MODEL, summary="abstained")
        seed = _seed(ctx.idea_text, self.dimension.value)
        start = seed % len(ctx.evidence)
        cited = [ctx.evidence[(start + k) % len(ctx.evidence)].evidence_id for k in range(2)]
        score = DimensionScore(
            dimension=self.dimension,
            score=1.5 + (seed % 31) / 10,  # 1.5 .. 4.5
            confidence=round(0.6 + (seed % 31) / 100, 2),  # 0.60 .. 0.90
            evidence_ids=sorted(set(cited)),
            reason=f"[stub] {self.dimension.value} estimated from {len(cited)} sources",
            rubric_version=STUB_RUBRICS,
            model=STUB_MODEL,
        )
        return AgentOutput(
            score, tokens_in, 120, model=STUB_MODEL, summary=f"score {score.score:.1f}"
        )


class StubEstimator(Agent[ValidateContext, float]):
    """Stands in for the build-effort estimate (person-hours) used by the feasibility gate."""

    name = "estimator"
    estimate: Usage = Usage(steps=1, tokens=500)

    async def run(self, ctx: ValidateContext) -> AgentOutput[float]:
        hours = float(40 + _seed(ctx.idea_text, "effort") % 260)
        return AgentOutput(hours, 400, 60, model=STUB_MODEL, summary=f"{hours:.0f} hours")


class StubCritic(Agent[ValidateContext, list[Objection]]):
    """Stands in for M12. A challenge is accepted only if every evidence id it cites was
    actually retrieved for this idea: claims without evidence change nothing."""

    name = "critic"
    estimate: Usage = Usage(steps=1, tokens=700)

    async def run(self, ctx: ValidateContext) -> AgentOutput[list[Objection]]:
        if ctx.challenge is None:
            return AgentOutput([], 500, 80, model=STUB_MODEL, summary="no objections")
        known = {e.evidence_id for e in ctx.evidence}
        if set(ctx.challenge.evidence_ids) <= known:
            return AgentOutput(
                [ctx.challenge], 600, 80, model=STUB_MODEL, summary="challenge accepted"
            )
        return AgentOutput(
            [], 600, 80, model=STUB_MODEL, summary="challenge rejected: unknown evidence ids"
        )


class StubGuard(Agent[ValidateContext, ScreenResponse]):
    """Stands in for the M12 input rail: lets every text through unchanged."""

    name = "guard"
    kind: StepKind = "tool_call"
    tool: str | None = "m12.screen"

    async def run(self, ctx: ValidateContext) -> AgentOutput[ScreenResponse]:
        out = ScreenResponse(allowed=True, text=ctx.idea_text)
        return AgentOutput(out, model=STUB_MODEL, summary="allowed (stub)")


class HttpGuard(Agent[ValidateContext, ScreenResponse]):
    """The M12 input rail: screens the idea text before any agent or model sees it."""

    name = "guard"
    kind: StepKind = "tool_call"
    tool: str | None = "m12.screen"

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def run(self, ctx: ValidateContext) -> AgentOutput[ScreenResponse]:
        body = ScreenRequest(text=ctx.idea_text[:4000] or "-", kind="idea")
        response = await self.client.post("/screen", json=body.model_dump(mode="json"))
        response.raise_for_status()
        out = ScreenResponse.model_validate(response.json())
        summary = "allowed" if out.allowed else "blocked: " + "; ".join(out.reasons)
        return AgentOutput(out, summary=summary)


class HttpCritic(Agent[ValidateContext, list[Objection]]):
    """The M12 critic: a challenge counts only if the critic finds it supported by the
    evidence it cites (rules first, then the model). Unsupported claims change nothing."""

    name = "critic"
    estimate: Usage = Usage(steps=1, tokens=800, cost_usd=0.0002)
    timeout_factor: float = 3.0

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def run(self, ctx: ValidateContext) -> AgentOutput[list[Objection]]:
        if ctx.challenge is None:
            return AgentOutput([], summary="no objections")
        c = ctx.challenge
        body = CheckRequest(
            claims=[Claim(claim=c.claim, evidence_ids=c.evidence_ids, dimension=c.dimension)],
            evidence=ctx.evidence[:50],
        )
        response = await self.client.post("/check", json=body.model_dump(mode="json"))
        response.raise_for_status()
        out = CheckResponse.model_validate(response.json())
        result = out.results[0]
        accepted = [c] if result.supported else []
        summary = ("challenge accepted: " if accepted else "challenge rejected: ") + result.reason
        return AgentOutput(
            accepted, out.tokens_in, out.tokens_out, out.cost_usd, summary=summary[:200]
        )


# ------------------------------------------------------------ discover stubs


class StubScout(Agent[DiscoverContext, list[Trend]]):
    """Stands in for one M4 scout (one public source)."""

    kind: StepKind = "tool_call"
    estimate: Usage = Usage(steps=1, pages=3)

    def __init__(self, source: str) -> None:
        self.source = source
        self.name = f"scout.{source}"
        self.tool = f"scout.{source}"

    async def run(self, ctx: DiscoverContext) -> AgentOutput[list[Trend]]:
        topics = ctx.profile.interests or ctx.profile.skills or ["developer tools"]
        trends = [
            Trend(
                name=f"{topic} {('assistant', 'tracker', 'marketplace')[i % 3]}",
                source=self.source,
                summary=f"[stub] rising {topic} projects on {self.source}",
            )
            for i, topic in enumerate(topics[:3])
        ]
        return AgentOutput(
            trends, pages=len(trends), model=STUB_MODEL, summary=f"{len(trends)} trends"
        )


class HttpScout(Agent[DiscoverContext, list[Trend]]):
    """A real M4 scout: asks the scouts service for recent items matching the student's
    first interest (or skill). M4 saves what it finds, so on-demand finds also grow the
    knowledge base. Errors raise, so the runner retries and traces them like any step."""

    kind: StepKind = "tool_call"
    estimate: Usage = Usage(steps=1, pages=1)
    LIMIT = 10

    def __init__(self, source: str, client: httpx.AsyncClient) -> None:
        self.source = source
        self.client = client
        self.name = f"scout.{source}"
        self.tool = f"scout.{source}"

    async def run(self, ctx: DiscoverContext) -> AgentOutput[list[Trend]]:
        topics = ctx.profile.interests or ctx.profile.skills
        query = topics[0] if topics else ""
        response = await self.client.post(
            f"/scout/{self.source}",
            json={"query": query, "limit": self.LIMIT, "days": 365},
            headers={"X-Run-Id": ctx.run_id} if ctx.run_id else None,
        )
        response.raise_for_status()
        items = response.json()["items"]
        trends = [
            Trend(
                name=str(i["title"])[:200],
                source=self.source,
                summary=(str(i["summary"]) or str(i["url"]))[:300],
            )
            for i in items
        ]
        return AgentOutput(
            trends, pages=1, summary=f"{len(trends)} items for {query or 'recent'!r}"
        )


class StubNicheAnalyst(Agent[DiscoverContext, list[str]]):
    """Stands in for M7: picks under-served niches from the trends."""

    name = "niche_analyst"
    estimate: Usage = Usage(steps=1, tokens=700)

    async def run(self, ctx: DiscoverContext) -> AgentOutput[list[str]]:
        names = sorted({t.name for t in ctx.trends})
        niches = [f"{name} for students" for name in names[:3]]
        return AgentOutput(niches, 500, 100, model=STUB_MODEL, summary=f"{len(niches)} niches")


class StubGenerator(Agent[DiscoverContext, list[IdeaDraft]]):
    """Stands in for M8: turns niches into idea drafts sized to the profile."""

    name = "generator"
    estimate: Usage = Usage(steps=1, tokens=1200)

    async def run(self, ctx: DiscoverContext) -> AgentOutput[list[IdeaDraft]]:
        skills = ", ".join(ctx.profile.skills) or "your skills"
        drafts = [
            IdeaDraft(
                title=niche[:200].capitalize(),
                text=(
                    f"[stub] Build a {niche} using {skills}. "
                    f"Scoped for {ctx.profile.team_size} people over "
                    f"{ctx.profile.weeks_available} weeks."
                ),
            )
            for niche in ctx.niches
        ]
        return AgentOutput(drafts, 800, 300, model=STUB_MODEL, summary=f"{len(drafts)} ideas")


class HttpNicheAnalyst(Agent[DiscoverContext, list[str]]):
    """The real M7: the current gaps (high demand, low supply) by name."""

    name = "niche_analyst"
    kind: StepKind = "tool_call"
    tool: str | None = "m7.gaps"
    estimate: Usage = Usage(steps=1)

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def run(self, ctx: DiscoverContext) -> AgentOutput[list[str]]:
        response = await self.client.get("/gaps", params={"limit": 10})
        response.raise_for_status()
        names = [str(g["niche_name"]) for g in response.json()]
        return AgentOutput(names, summary=f"{len(names)} gaps: " + "; ".join(names[:3]))


class HttpGenerator(Agent[DiscoverContext, list[IdeaDraft]]):
    """The real M8: Gap Analyst, Ideator, Skeptic and Critic debate (at most 3 rounds).
    Only ideas that survive with their gap evidence come back."""

    name = "generator"
    # Measured on compose: about 6,000-12,000 tokens for 3 ideas over 1-2 rounds.
    estimate: Usage = Usage(steps=1, tokens=10000, cost_usd=0.002)
    timeout_factor: float = 10.0  # up to 3 rounds of Ideator, Skeptic and Critic calls
    COUNT = 3

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.client = client

    async def run(self, ctx: DiscoverContext) -> AgentOutput[list[IdeaDraft]]:
        body = GenerateRequest(
            profile=ctx.profile, trends=[t.name[:200] for t in ctx.trends[:30]], count=self.COUNT
        )
        response = await self.client.post("/generate", json=body.model_dump(mode="json"))
        response.raise_for_status()
        out = GenerateResponse.model_validate(response.json())
        drafts = [
            IdeaDraft(i.title, i.text, i.niche_name, tuple(i.evidence_ids)) for i in out.ideas
        ]
        summary = f"{len(drafts)} ideas survived, {out.dropped} dropped, {out.rounds} round(s)"
        return AgentOutput(drafts, out.tokens_in, out.tokens_out, out.cost_usd, summary=summary)


# ---------------------------------------------------------------- the set


@dataclass
class AgentSet:
    """All agents the orchestrator uses. Tests and later modules swap single entries."""

    retriever: Agent[ValidateContext, list[EvidenceItem]]
    scorers: list[Agent[ValidateContext, DimensionScore]]
    estimator: Agent[ValidateContext, float]
    critic: Agent[ValidateContext, list[Objection]]
    guard: Agent[ValidateContext, ScreenResponse]
    scouts: list[Agent[DiscoverContext, list[Trend]]]
    niche_analyst: Agent[DiscoverContext, list[str]]
    generator: Agent[DiscoverContext, list[IdeaDraft]]
    rubrics_version: str = STUB_RUBRICS  # the rubric set behind the scorers (cache key)


def stub_agents() -> AgentSet:
    return AgentSet(
        retriever=StubRetriever(),
        scorers=[StubScorer(d) for d in Dimension],
        estimator=StubEstimator(),
        critic=StubCritic(),
        guard=StubGuard(),
        scouts=[StubScout(s) for s in ("hn", "github", "yc")],
        niche_analyst=StubNicheAnalyst(),
        generator=StubGenerator(),
    )
