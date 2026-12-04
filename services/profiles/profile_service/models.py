"""Database tables (Guide Figure 1, application data). Changes need a new migration."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import UserDefinedType

# JSONB on Postgres (indexable), plain JSON elsewhere (SQLite in unit tests).
JsonType = JSON().with_variant(JSONB(), "postgresql")  # type: ignore[no-untyped-call]


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


def utc_now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("u"))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Profile(Base):
    """One profile per user. `version` goes up on every change and is part of cache keys."""

    __tablename__ = "profiles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JsonType)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Idea(Base):
    __tablename__ = "ideas"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("idea"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(16))  # own | generated
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class IdeaVersion(Base):
    __tablename__ = "idea_versions"
    __table_args__ = (UniqueConstraint("idea_id", "version"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("iv"))
    idea_id: Mapped[str] = mapped_column(ForeignKey("ideas.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class VerdictRecord(Base):
    """A verdict for one idea version. `payload` is the full Verdict JSON from M11."""

    __tablename__ = "verdicts"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: new_id("v"))
    idea_version_id: Mapped[str] = mapped_column(ForeignKey("idea_versions.id"), index=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    verdict: Mapped[str] = mapped_column(String(32))
    stability: Mapped[str] = mapped_column(String(16))
    score: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class DimensionScoreRecord(Base):
    """One row per dimension, so ideas can be compared and queried per dimension (U9)."""

    __tablename__ = "dimension_scores"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    verdict_id: Mapped[str] = mapped_column(ForeignKey("verdicts.id"), index=True)
    dimension: Mapped[str] = mapped_column(String(32))
    score: Mapped[float] = mapped_column(Float)
    confidence: Mapped[float] = mapped_column(Float)
    evidence_ids: Mapped[list[str]] = mapped_column(JsonType)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(64))
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    decision: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class RunIndex(Base):
    """One row per Discover/Validate run; detailed steps live in the trace files (M13)."""

    __tablename__ = "traces_index"
    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), index=True)
    workflow: Mapped[str] = mapped_column(String(16))  # discover | validate
    status: Mapped[str] = mapped_column(String(16))
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    idea_id: Mapped[str] = mapped_column(ForeignKey("ideas.id"), index=True)
    turns: Mapped[list[dict[str, Any]]] = mapped_column(JsonType, default=list)


class RawItem(Base):
    """One item a scout (M4) found on a public source, before ingestion (M6i) turns it
    into idea cards. Unique per source and source id: re-scouting updates the row."""

    __tablename__ = "raw_items"
    __table_args__ = (UniqueConstraint("source", "external_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(16))  # hn | github | yc
    external_id: Mapped[str] = mapped_column(String(128))
    title: Mapped[str] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(2000))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonType)  # the whole SourceItem
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, index=True
    )
    seen_count: Mapped[int] = mapped_column(Integer, default=1)


class Vector(UserDefinedType[list[float]]):
    """pgvector's `vector(n)` column. M2 never reads embeddings; the type is declared here
    so the model matches migration 0003 (the knowledge base, M6, reads and writes it)."""

    cache_ok = True

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({self.dim})"


EMBEDDING_DIM = 384  # bge-small-en-v1.5 (ADR 0008)


class IdeaCardRecord(Base):
    """A product, company or project built from a raw item by ingestion (M6i). A card that
    duplicates an earlier one keeps its row (re-runs stay stable) but points to it in
    `duplicate_of` and is left out of search."""

    __tablename__ = "idea_cards"
    __table_args__ = (UniqueConstraint("source", "external_id"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    source: Mapped[str] = mapped_column(String(16))
    external_id: Mapped[str] = mapped_column(String(128))
    name: Mapped[str] = mapped_column(String(200))
    summary: Mapped[str] = mapped_column(String(500))
    problem: Mapped[str] = mapped_column(Text, default="")
    customer: Mapped[str] = mapped_column(Text, default="")
    niche_tags: Mapped[list[str]] = mapped_column(JsonType, default=list)
    stage: Mapped[str] = mapped_column(String(32))
    funding_usd: Mapped[int | None] = mapped_column(Integer)
    url: Mapped[str] = mapped_column(String(2000))
    url_key: Mapped[str] = mapped_column(String(300), index=True)
    name_key: Mapped[str | None] = mapped_column(String(200), index=True)
    published_at: Mapped[date | None] = mapped_column(Date, index=True)
    fetched_at: Mapped[date] = mapped_column(Date)
    text: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    duplicate_of: Mapped[str | None] = mapped_column(ForeignKey("idea_cards.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class CardChunk(Base):
    """One searchable piece of a card: its text (full-text index) and its embedding
    (HNSW index). Evidence ids are `<card id>#c<chunk_no>`."""

    __tablename__ = "card_chunks"
    card_id: Mapped[str] = mapped_column(
        ForeignKey("idea_cards.id", ondelete="CASCADE"), primary_key=True
    )
    chunk_no: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))


class IngestRun(Base):
    """One ingestion run (M6i): what it saw and changed. The last successful run's start
    is where the next incremental run begins; the history feeds freshness reports."""

    __tablename__ = "ingest_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))  # running | ok | failed
    full: Mapped[int] = mapped_column(Integer, default=0)  # 1 = re-read every raw item
    raw_seen: Mapped[int] = mapped_column(Integer, default=0)
    cards_new: Mapped[int] = mapped_column(Integer, default=0)
    cards_updated: Mapped[int] = mapped_column(Integer, default=0)
    cards_unchanged: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    chunks_embedded: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class AnalysisRun(Base):
    """One run of the niche and trend analysis (M7): how many cards it clustered, the
    number of niches chosen (k) and how many niches were kept, created or retired."""

    __tablename__ = "analysis_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16))  # running | ok | failed
    config_version: Mapped[str] = mapped_column(String(32))
    cards: Mapped[int] = mapped_column(Integer, default=0)
    k: Mapped[int] = mapped_column(Integer, default=0)
    silhouette: Mapped[float | None] = mapped_column(Float)
    niches_kept: Mapped[int] = mapped_column(Integer, default=0)
    niches_new: Mapped[int] = mapped_column(Integer, default=0)
    niches_retired: Mapped[int] = mapped_column(Integer, default=0)
    gaps: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class Niche(Base):
    """A cluster of idea cards with a name from its most distinctive words. A niche keeps
    its id across runs while its centroid stays close; retired niches stay (active = 0)
    so old references still resolve."""

    __tablename__ = "niches"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    keywords: Mapped[list[str]] = mapped_column(JsonType, default=list)
    size: Mapped[int] = mapped_column(Integer)
    trend: Mapped[str] = mapped_column(String(16))  # rising | flat | saturated
    trend_slope: Mapped[float] = mapped_column(Float)
    growth: Mapped[float] = mapped_column(Float)
    centroid: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM))
    active: Mapped[int] = mapped_column(Integer, index=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("analysis_runs.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class CardNiche(Base):
    """Which niche a card belongs to (one niche per card) and how close it is."""

    __tablename__ = "card_niches"
    card_id: Mapped[str] = mapped_column(
        ForeignKey("idea_cards.id", ondelete="CASCADE"), primary_key=True
    )
    niche_id: Mapped[str] = mapped_column(ForeignKey("niches.id"), index=True)
    similarity: Mapped[float] = mapped_column(Float)


class NicheStat(Base):
    """One month of one niche: products launched, Hacker News attention (points +
    comments) and the niche's share of all launches that month (averaged per source)."""

    __tablename__ = "niche_stats"
    niche_id: Mapped[str] = mapped_column(ForeignKey("niches.id"), primary_key=True)
    month: Mapped[date] = mapped_column(Date, primary_key=True)
    launches: Mapped[int] = mapped_column(Integer)
    mentions: Mapped[int] = mapped_column(Integer)
    share: Mapped[float] = mapped_column(Float)


class NicheGap(Base):
    """A niche with more demand than supply, with the evidence ids that show it. Feeds the
    idea generator (M8) and the scorers (M9)."""

    __tablename__ = "niche_gaps"
    niche_id: Mapped[str] = mapped_column(ForeignKey("niches.id"), primary_key=True)
    rank: Mapped[int] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(Float)
    demand: Mapped[float] = mapped_column(Float)
    supply: Mapped[int] = mapped_column(Integer)
    growth: Mapped[float] = mapped_column(Float)
    evidence_ids: Mapped[list[str]] = mapped_column(JsonType, default=list)
    reason: Mapped[str] = mapped_column(Text)
    run_id: Mapped[int] = mapped_column(ForeignKey("analysis_runs.id"))
