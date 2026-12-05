"""Database access for the niche and trend analyst (M7).

Reads the knowledge base (M6: `idea_cards`, `card_chunks`, and `raw_items` for the
source signals) and writes the tables of M2's migration 0004. One migration history for
the shared database (ADR 0001): the tables here only mirror the migration's columns.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import numpy as np
from sqlalchemy import (
    JSON,
    Column,
    Date,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    cast,
    delete,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.types import UserDefinedType

from .cluster import Matrix
from .trends import CardFacts, Gap, NicheTrend

EMBEDDING_DIM = 384  # the knowledge base's embedding model (ADR 0008)


class Vector(UserDefinedType[list[float]]):
    """pgvector's `vector(n)`, sent as text and cast in SQL (no extra package)."""

    cache_ok = True

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({self.dim})"

    def bind_processor(self, dialect: Any) -> Any:
        def process(value: Sequence[float] | None) -> str | None:
            if value is None:
                return None
            return "[" + ",".join(f"{v:.6f}" for v in value) + "]"

        return process

    def bind_expression(self, bindvalue: Any) -> Any:
        return cast(bindvalue, self)


def parse_vector(literal: str) -> list[float]:
    return [float(v) for v in literal.strip("[]").split(",")]


JsonType = JSON().with_variant(JSONB(), "postgresql")  # type: ignore[no-untyped-call]
TS = DateTime(timezone=True)
metadata = MetaData()

# Mirror services/profiles/migrations/versions/0004_niches.py.
analysis_runs = Table(
    "analysis_runs",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("started_at", TS, nullable=False),
    Column("finished_at", TS),
    Column("status", String(16), nullable=False),
    Column("config_version", String(32), nullable=False),
    Column("cards", Integer, nullable=False),
    Column("k", Integer, nullable=False),
    Column("silhouette", Float),
    Column("niches_kept", Integer, nullable=False),
    Column("niches_new", Integer, nullable=False),
    Column("niches_retired", Integer, nullable=False),
    Column("gaps", Integer, nullable=False),
    Column("error", Text),
)
niches = Table(
    "niches",
    metadata,
    Column("id", String(16), primary_key=True),
    Column("name", String(200), nullable=False),
    Column("keywords", JsonType, nullable=False),
    Column("size", Integer, nullable=False),
    Column("trend", String(16), nullable=False),
    Column("trend_slope", Float, nullable=False),
    Column("growth", Float, nullable=False),
    Column("centroid", Vector(EMBEDDING_DIM), nullable=False),
    Column("active", Integer, nullable=False),
    Column("run_id", Integer, ForeignKey("analysis_runs.id"), nullable=False),
    Column("created_at", TS, nullable=False),
    Column("updated_at", TS, nullable=False),
)
card_niches = Table(
    "card_niches",
    metadata,
    Column("card_id", String(32), primary_key=True),
    Column("niche_id", String(16), ForeignKey("niches.id"), nullable=False),
    Column("similarity", Float, nullable=False),
)
niche_stats = Table(
    "niche_stats",
    metadata,
    Column("niche_id", String(16), ForeignKey("niches.id"), primary_key=True),
    Column("month", Date, primary_key=True),
    Column("launches", Integer, nullable=False),
    Column("mentions", Integer, nullable=False),
    Column("share", Float, nullable=False),
)
niche_gaps = Table(
    "niche_gaps",
    metadata,
    Column("niche_id", String(16), ForeignKey("niches.id"), primary_key=True),
    Column("rank", Integer, nullable=False),
    Column("score", Float, nullable=False),
    Column("demand", Float, nullable=False),
    Column("supply", Integer, nullable=False),
    Column("growth", Float, nullable=False),
    Column("evidence_ids", JsonType, nullable=False),
    Column("reason", Text, nullable=False),
    Column("run_id", Integer, ForeignKey("analysis_runs.id"), nullable=False),
)

# Attention per card from the scout's source signals (raw_items.payload is a SourceItem).
_CARDS_SQL = """
SELECT c.id, c.source, c.published_at,
       left(c.name || '. ' || c.summary || ' ' || c.text, 1500) AS doc,
       CASE c.source
         WHEN 'hn' THEN coalesce((r.payload->'metrics'->>'points')::float, 0)
                      + coalesce((r.payload->'metrics'->>'comments')::float, 0)
         WHEN 'github' THEN coalesce((r.payload->'metrics'->>'stars')::float, 0)
         ELSE 0 END AS attention,
       e.embedding::text AS embedding
FROM idea_cards c
JOIN (SELECT card_id, avg(embedding) AS embedding FROM card_chunks GROUP BY card_id) e
  ON e.card_id = c.id
LEFT JOIN raw_items r ON r.source = c.source AND r.external_id = c.external_id
WHERE c.duplicate_of IS NULL
ORDER BY c.id
"""


@dataclass(frozen=True)
class CardData:
    ids: list[str]
    vectors: Matrix
    docs: list[str]
    sources: list[str]
    published: list[date | None]
    attention: list[float]

    def facts(self, niche_of: Sequence[str]) -> list[CardFacts]:
        return [
            CardFacts(card_id, niche, source, pub, att)
            for card_id, niche, source, pub, att in zip(
                self.ids, niche_of, self.sources, self.published, self.attention, strict=True
            )
        ]


@dataclass(frozen=True)
class NicheRow:
    id: str
    name: str
    keywords: list[str]
    size: int
    centroid: list[float]
    trend: NicheTrend


class AnalystStore:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    # ------------------------------------------------------------------ runs

    def start_run(self, config_version: str) -> int:
        with self.engine.begin() as conn:
            run_id = conn.execute(
                insert(analysis_runs)
                .values(
                    started_at=datetime.now(UTC),
                    status="running",
                    config_version=config_version,
                    cards=0,
                    k=0,
                    niches_kept=0,
                    niches_new=0,
                    niches_retired=0,
                    gaps=0,
                )
                .returning(analysis_runs.c.id)
            ).scalar_one()
        return int(run_id)

    def finish_run(self, run_id: int, counts: dict[str, Any], error: str | None) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                update(analysis_runs)
                .where(analysis_runs.c.id == run_id)
                .values(
                    finished_at=datetime.now(UTC),
                    status="failed" if error else "ok",
                    error=error,
                    **counts,
                )
            )

    # ------------------------------------------------------------------ reads

    def load_cards(self) -> CardData:
        with self.engine.connect() as conn:
            rows = conn.execute(text(_CARDS_SQL)).all()
        vectors = (
            np.asarray([parse_vector(r.embedding) for r in rows], dtype=np.float32)
            if rows
            else np.zeros((0, EMBEDDING_DIM), dtype=np.float32)
        )
        return CardData(
            ids=[r.id for r in rows],
            vectors=vectors,
            docs=[r.doc for r in rows],
            sources=[r.source for r in rows],
            published=[r.published_at for r in rows],
            attention=[float(r.attention) for r in rows],
        )

    def active_centroids(self) -> dict[str, list[float]]:
        with self.engine.connect() as conn:
            rows = conn.execute(
                text("SELECT id, centroid::text AS c FROM niches WHERE active = 1 ORDER BY id")
            ).all()
        return {r.id: parse_vector(r.c) for r in rows}

    # ------------------------------------------------------------------ write

    def save(
        self,
        run_id: int,
        rows: Sequence[NicheRow],
        assignments: Sequence[tuple[str, str, float]],
        gaps: Sequence[Gap],
    ) -> int:
        """Replace the analysis in one transaction: readers see the old result or the new
        one, never a mix. Returns how many niches were retired."""
        now = datetime.now(UTC)
        keep = [r.id for r in rows]
        with self.engine.begin() as conn:
            conn.execute(delete(niche_gaps))
            conn.execute(delete(card_niches))
            conn.execute(delete(niche_stats))
            retired = conn.execute(
                update(niches)
                .where(niches.c.active == 1, niches.c.id.not_in(keep))
                .values(active=0, updated_at=now)
            ).rowcount
            for r in rows:
                values = {
                    "name": r.name,
                    "keywords": r.keywords,
                    "size": r.size,
                    "trend": r.trend.trend.value,
                    "trend_slope": r.trend.slope,
                    "growth": r.trend.growth,
                    "centroid": r.centroid,
                    "active": 1,
                    "run_id": run_id,
                    "updated_at": now,
                }
                stmt = pg_insert(niches).values(id=r.id, created_at=now, **values)
                conn.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=values))
            if assignments:
                conn.execute(
                    insert(card_niches),
                    [{"card_id": c, "niche_id": n, "similarity": s} for c, n, s in assignments],
                )
            stats = [
                {
                    "niche_id": r.id,
                    "month": m.month,
                    "launches": m.launches,
                    "mentions": m.mentions,
                    "share": m.share,
                }
                for r in rows
                for m in r.trend.months
            ]
            if stats:
                conn.execute(insert(niche_stats), stats)
            if gaps:
                conn.execute(
                    insert(niche_gaps),
                    [
                        {
                            "niche_id": g.niche_id,
                            "rank": i,
                            "score": g.score,
                            "demand": g.demand,
                            "supply": g.supply,
                            "growth": g.growth,
                            "evidence_ids": [f"{c}#c0" for c in g.evidence_card_ids],
                            "reason": g.reason,
                            "run_id": run_id,
                        }
                        for i, g in enumerate(gaps, start=1)
                    ],
                )
        return int(retired or 0)

    # ------------------------------------------------------------------ API reads

    _NICHE_COLS = (
        niches.c.id,
        niches.c.name,
        niches.c.keywords,
        niches.c.size,
        niches.c.trend,
        niches.c.trend_slope,
        niches.c.growth,
    )

    @staticmethod
    def _niche(row: Any) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "keywords": list(row.keywords),
            "size": row.size,
            "trend": row.trend,
            "trend_slope": row.trend_slope,
            "growth": row.growth,
        }

    def list_niches(self, trend: str | None = None) -> list[dict[str, Any]]:
        stmt = select(*self._NICHE_COLS).where(niches.c.active == 1)
        if trend:
            stmt = stmt.where(niches.c.trend == trend)
        stmt = stmt.order_by(niches.c.size.desc(), niches.c.id)
        with self.engine.connect() as conn:
            return [self._niche(r) for r in conn.execute(stmt)]

    def niche(self, niche_id: str, examples: int = 5) -> dict[str, Any] | None:
        """One niche (active or retired) with its monthly series and the cards closest to
        its centre."""
        with self.engine.connect() as conn:
            row = conn.execute(select(*self._NICHE_COLS).where(niches.c.id == niche_id)).first()
            if row is None:
                return None
            months = conn.execute(
                select(niche_stats)
                .where(niche_stats.c.niche_id == niche_id)
                .order_by(niche_stats.c.month)
            ).all()
            cards = conn.execute(
                select(card_niches.c.card_id)
                .where(card_niches.c.niche_id == niche_id)
                .order_by(card_niches.c.similarity.desc(), card_niches.c.card_id)
                .limit(examples)
            ).scalars()
            detail = self._niche(row)
            detail["months"] = [
                {"month": m.month, "launches": m.launches, "mentions": m.mentions, "share": m.share}
                for m in months
            ]
            detail["example_cards"] = list(cards)
            return detail

    def gaps(self, limit: int) -> list[dict[str, Any]]:
        stmt = (
            select(niche_gaps, niches.c.name.label("niche_name"))
            .join(niches, niches.c.id == niche_gaps.c.niche_id)
            .order_by(niche_gaps.c.rank)
            .limit(limit)
        )
        with self.engine.connect() as conn:
            return [
                {
                    "niche_id": r.niche_id,
                    "niche_name": r.niche_name,
                    "rank": r.rank,
                    "score": r.score,
                    "demand": r.demand,
                    "supply": r.supply,
                    "growth": r.growth,
                    "evidence_ids": list(r.evidence_ids),
                    "reason": r.reason,
                }
                for r in conn.execute(stmt)
            ]

    def niches_of_cards(self, card_ids: Sequence[str]) -> dict[str, str]:
        if not card_ids:
            return {}
        stmt = select(card_niches.c.card_id, card_niches.c.niche_id).where(
            card_niches.c.card_id.in_(list(card_ids))
        )
        with self.engine.connect() as conn:
            return {r.card_id: r.niche_id for r in conn.execute(stmt)}

    def last_run(self) -> dict[str, Any] | None:
        stmt = (
            select(analysis_runs)
            .where(analysis_runs.c.status == "ok")
            .order_by(analysis_runs.c.id.desc())
            .limit(1)
        )
        with self.engine.connect() as conn:
            row = conn.execute(stmt).first()
        return None if row is None else dict(row._mapping)

    def ready(self) -> None:
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM niches LIMIT 1"))
