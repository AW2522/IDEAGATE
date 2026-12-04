"""Database access for the knowledge base (M6 and M6i), Postgres + pgvector only.

The tables come from M2's Alembic migrations 0002 (raw_items) and 0003 (cards, chunks,
runs): one migration history for the shared database (ADR 0001). This module mirrors
their columns and holds every query ingestion and search need.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    Connection,
    Date,
    DateTime,
    Engine,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    and_,
    bindparam,
    cast,
    delete,
    func,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.types import UserDefinedType

from ideagate_common.schemas import SourceItem

from .cards import CardDraft
from .inference import EMBEDDING_DIM


class Vector(UserDefinedType[list[float]]):
    """pgvector's `vector(n)`. Values travel as text ('[0.1,0.2,...]') and are cast in
    SQL, so no extra Python package is needed."""

    cache_ok = True

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({self.dim})"

    def bind_processor(self, dialect: Any) -> Any:
        def process(value: Sequence[float] | None) -> str | None:
            return None if value is None else vector_literal(value)

        return process

    def bind_expression(self, bindvalue: Any) -> Any:
        return cast(bindvalue, self)


def vector_literal(values: Sequence[float]) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in values) + "]"


JsonType = JSON().with_variant(JSONB(), "postgresql")  # type: ignore[no-untyped-call]
TS = DateTime(timezone=True)
metadata = MetaData()

# Mirrors services/profiles/migrations/versions/0002_raw_items.py (read only here).
raw_items = Table(
    "raw_items",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("source", String(16)),
    Column("external_id", String(128)),
    Column("title", String(500)),
    Column("url", String(2000)),
    Column("payload", JsonType),
    Column("first_seen_at", TS),
    Column("last_seen_at", TS),
    Column("seen_count", Integer),
)

# Mirror services/profiles/migrations/versions/0003_knowledge_base.py.
idea_cards = Table(
    "idea_cards",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("source", String(16), nullable=False),
    Column("external_id", String(128), nullable=False),
    Column("name", String(200), nullable=False),
    Column("summary", String(500), nullable=False),
    Column("problem", Text, nullable=False),
    Column("customer", Text, nullable=False),
    Column("niche_tags", JsonType, nullable=False),
    Column("stage", String(32), nullable=False),
    Column("funding_usd", Integer),
    Column("url", String(2000), nullable=False),
    Column("url_key", String(300), nullable=False),
    Column("name_key", String(200)),
    Column("published_at", Date),
    Column("fetched_at", Date, nullable=False),
    Column("text", Text, nullable=False),
    Column("content_hash", String(64), nullable=False),
    Column("duplicate_of", String(32), ForeignKey("idea_cards.id")),
    Column("created_at", TS, nullable=False),
    Column("updated_at", TS, nullable=False),
)
card_chunks = Table(
    "card_chunks",
    metadata,
    Column("card_id", String(32), ForeignKey("idea_cards.id"), primary_key=True),
    Column("chunk_no", Integer, primary_key=True),
    Column("text", Text, nullable=False),
    Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
)
ingest_runs = Table(
    "ingest_runs",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("started_at", TS, nullable=False),
    Column("finished_at", TS),
    Column("status", String(16), nullable=False),
    Column("full", Integer, nullable=False),
    Column("raw_seen", Integer, nullable=False),
    Column("cards_new", Integer, nullable=False),
    Column("cards_updated", Integer, nullable=False),
    Column("cards_unchanged", Integer, nullable=False),
    Column("duplicates", Integer, nullable=False),
    Column("chunks_embedded", Integer, nullable=False),
    Column("error", Text),
)

RUN_COUNTERS = (
    "raw_seen",
    "cards_new",
    "cards_updated",
    "cards_unchanged",
    "duplicates",
    "chunks_embedded",
)


@dataclass(frozen=True)
class Filters:
    sources: tuple[str, ...] = ()
    niches: tuple[str, ...] = ()
    published_after: date | None = None
    published_before: date | None = None


@dataclass(frozen=True)
class Candidate:
    """One chunk found by one of the two searches, with its rank in that search."""

    card_id: str
    chunk_no: int
    rank: int


@dataclass(frozen=True)
class ChunkHit:
    card_id: str
    chunk_no: int
    text: str
    name: str
    source: str
    url: str
    published_at: date | None
    niche_tags: list[str]


class KbStore:
    def __init__(self, engine: Engine) -> None:
        if engine.dialect.name != "postgresql":
            raise ValueError("the knowledge base needs Postgres with pgvector")
        self.engine = engine

    # ------------------------------------------------------------ ingestion

    def last_successful_start(self) -> datetime | None:
        query = select(func.max(ingest_runs.c.started_at)).where(ingest_runs.c.status == "ok")
        with self.engine.connect() as conn:
            value: datetime | None = conn.execute(query).scalar_one()
            return value

    def start_run(self, *, full: bool) -> int:
        values: dict[str, Any] = dict.fromkeys(RUN_COUNTERS, 0)
        values.update(started_at=datetime.now(UTC), status="running", full=int(full))
        with self.engine.begin() as conn:
            run_id: int = conn.execute(
                insert(ingest_runs).values(**values).returning(ingest_runs.c.id)
            ).scalar_one()
            return run_id

    def finish_run(self, run_id: int, counts: dict[str, int], error: str | None) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                update(ingest_runs)
                .where(ingest_runs.c.id == run_id)
                .values(
                    finished_at=datetime.now(UTC),
                    status="failed" if error else "ok",
                    error=error,
                    **{k: counts.get(k, 0) for k in RUN_COUNTERS},
                )
            )

    def raw_batches(self, since: datetime | None, size: int = 500) -> Iterator[list[SourceItem]]:
        """Raw items seen since `since` (all when None), oldest first, in batches. The
        order is fixed (first seen, then id), so duplicate detection always keeps the
        same card as the original."""
        last = (datetime.min.replace(tzinfo=UTC), 0)
        while True:
            query = (
                select(raw_items.c.id, raw_items.c.first_seen_at, raw_items.c.payload)
                .where(
                    (raw_items.c.first_seen_at > last[0])
                    | and_(raw_items.c.first_seen_at == last[0], raw_items.c.id > last[1])
                )
                .order_by(raw_items.c.first_seen_at, raw_items.c.id)
                .limit(size)
            )
            if since is not None:
                query = query.where(raw_items.c.last_seen_at >= since)
            with self.engine.connect() as conn:
                rows = conn.execute(query).all()
            if not rows:
                return
            yield [SourceItem.model_validate(r.payload) for r in rows]
            last = (rows[-1].first_seen_at, rows[-1].id)

    def hashes(self, card_ids: Sequence[str]) -> dict[str, str]:
        query = select(idea_cards.c.id, idea_cards.c.content_hash).where(
            idea_cards.c.id.in_(card_ids)
        )
        with self.engine.connect() as conn:
            return {r.id: r.content_hash for r in conn.execute(query)}

    def find_duplicate(
        self,
        conn: Connection,
        draft: CardDraft,
        first_vector: Sequence[float],
        min_similarity: float,
    ) -> str | None:
        """The original this card repeats, if any: an earlier card (not itself a
        duplicate) with the same page, or with the same product name and similar text."""
        same_page = conn.execute(
            select(idea_cards.c.id)
            .where(
                idea_cards.c.url_key == draft.url_key,
                idea_cards.c.id != draft.card.id,
                idea_cards.c.duplicate_of.is_(None),
            )
            .order_by(idea_cards.c.created_at, idea_cards.c.id)
            .limit(1)
        ).scalar()
        if same_page:
            return str(same_page)
        if not draft.name_key:
            return None
        similar = conn.execute(
            text(
                "SELECT k.id FROM idea_cards k JOIN card_chunks c "
                "ON c.card_id = k.id AND c.chunk_no = 1 "
                "WHERE k.name_key = :name AND k.id <> :id AND k.duplicate_of IS NULL "
                "AND 1 - (c.embedding <=> CAST(:vec AS vector)) >= :min "
                "ORDER BY k.created_at, k.id LIMIT 1"
            ),
            {
                "name": draft.name_key,
                "id": draft.card.id,
                "vec": vector_literal(first_vector),
                "min": min_similarity,
            },
        ).scalar()
        return str(similar) if similar else None

    def save(
        self,
        conn: Connection,
        draft: CardDraft,
        vectors: Sequence[Sequence[float]],
        duplicate_of: str | None,
    ) -> None:
        """Insert or replace one card and its chunks (in the caller's transaction)."""
        now = datetime.now(UTC)
        card = draft.card
        values = {
            "id": card.id,
            "source": card.source,
            "external_id": draft.external_id,
            "name": card.name,
            "summary": card.summary,
            "problem": card.problem,
            "customer": card.customer,
            "niche_tags": card.niche_tags,
            "stage": card.stage,
            "funding_usd": card.funding_usd,
            "url": card.url,
            "url_key": draft.url_key,
            "name_key": draft.name_key,
            "published_at": card.published_at,
            "fetched_at": card.fetched_at,
            "text": card.text,
            "content_hash": draft.content_hash,
            "duplicate_of": duplicate_of,
            "created_at": now,
            "updated_at": now,
        }
        stmt = pg_insert(idea_cards).values(**values)
        conn.execute(
            stmt.on_conflict_do_update(
                index_elements=["id"],
                set_={k: stmt.excluded[k] for k in values if k not in ("id", "created_at")},
            )
        )
        conn.execute(delete(card_chunks).where(card_chunks.c.card_id == card.id))
        if draft.chunks:
            conn.execute(
                insert(card_chunks),
                [
                    {"card_id": card.id, "chunk_no": n, "text": t, "embedding": list(v)}
                    for n, (t, v) in enumerate(zip(draft.chunks, vectors, strict=True), start=1)
                ],
            )

    def touch(self, card_ids: Sequence[str], fetched_at: date) -> None:
        """Unchanged cards seen again: only their fetch date moves (freshness)."""
        if card_ids:
            with self.engine.begin() as conn:
                conn.execute(
                    update(idea_cards)
                    .where(idea_cards.c.id.in_(card_ids))
                    .values(fetched_at=fetched_at)
                )

    # --------------------------------------------------------------- search

    @staticmethod
    def _filter_sql(filters: Filters) -> tuple[str, dict[str, Any]]:
        clauses = ["k.duplicate_of IS NULL"]
        params: dict[str, Any] = {}
        if filters.sources:
            clauses.append("k.source IN :sources")
            params["sources"] = list(filters.sources)
        if filters.niches:
            clauses.append("k.niche_tags ?| CAST(:niches AS text[])")
            params["niches"] = list(filters.niches)
        if filters.published_after:
            clauses.append("k.published_at >= :after")
            params["after"] = filters.published_after
        if filters.published_before:
            clauses.append("k.published_at <= :before")
            params["before"] = filters.published_before
        return " AND ".join(clauses), params

    def _run(self, sql: str, params: dict[str, Any], expanding: bool) -> list[Any]:
        query = text(sql)
        if expanding:
            query = query.bindparams(bindparam("sources", expanding=True))
        with self.engine.begin() as conn:
            # Keep filtered vector search accurate: let the HNSW index scan on past
            # rows the filter removes (pgvector 0.8), and look at more neighbours.
            conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
            conn.execute(text("SET LOCAL hnsw.ef_search = 100"))
            return list(conn.execute(query, params))

    def vector_candidates(
        self, query_vector: Sequence[float], filters: Filters, limit: int
    ) -> list[Candidate]:
        where, params = self._filter_sql(filters)
        sql = (
            "SELECT c.card_id, c.chunk_no FROM card_chunks c "
            f"JOIN idea_cards k ON k.id = c.card_id WHERE {where} "
            "ORDER BY c.embedding <=> CAST(:vec AS vector) LIMIT :limit"
        )
        params.update(vec=vector_literal(query_vector), limit=limit)
        rows = self._run(sql, params, bool(filters.sources))
        return [Candidate(r.card_id, r.chunk_no, rank) for rank, r in enumerate(rows, 1)]

    def text_candidates(self, query: str, filters: Filters, limit: int) -> list[Candidate]:
        """Postgres full-text search. Any of the query's words may match (OR), and
        chunks matching more of them, more closely, rank higher (ts_rank_cd)."""
        where, params = self._filter_sql(filters)
        sql = (
            "WITH q AS (SELECT to_tsquery('english', "
            "replace(plainto_tsquery('english', :query)::text, ' & ', ' | ')) AS tsq) "
            "SELECT c.card_id, c.chunk_no FROM card_chunks c "
            "JOIN idea_cards k ON k.id = c.card_id, q "
            f"WHERE q.tsq <> ''::tsquery AND to_tsvector('english', c.text) @@ q.tsq AND {where} "
            "ORDER BY ts_rank_cd(to_tsvector('english', c.text), q.tsq) DESC, c.card_id "
            "LIMIT :limit"
        )
        params.update(query=query, limit=limit)
        rows = self._run(sql, params, bool(filters.sources))
        return [Candidate(r.card_id, r.chunk_no, rank) for rank, r in enumerate(rows, 1)]

    def chunks(self, keys: Sequence[tuple[str, int]]) -> dict[tuple[str, int], ChunkHit]:
        if not keys:
            return {}
        sql = text(
            "SELECT c.card_id, c.chunk_no, c.text, k.name, k.source, k.url, "
            "k.published_at, k.niche_tags FROM card_chunks c "
            "JOIN idea_cards k ON k.id = c.card_id "
            "WHERE (c.card_id, c.chunk_no) IN (SELECT * FROM unnest("
            "CAST(:ids AS text[]), CAST(:nos AS int[])))"
        )
        params = {"ids": [k[0] for k in keys], "nos": [k[1] for k in keys]}
        with self.engine.connect() as conn:
            rows = conn.execute(sql, params)
            return {
                (r.card_id, r.chunk_no): ChunkHit(
                    r.card_id,
                    r.chunk_no,
                    r.text,
                    r.name,
                    r.source,
                    r.url,
                    r.published_at,
                    list(r.niche_tags or []),
                )
                for r in rows
            }

    def card(self, card_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(select(idea_cards).where(idea_cards.c.id == card_id)).first()
            if row is None:
                return None
            chunks = conn.execute(
                select(card_chunks.c.chunk_no, card_chunks.c.text)
                .where(card_chunks.c.card_id == card_id)
                .order_by(card_chunks.c.chunk_no)
            ).all()
        out = dict(row._mapping)
        out["chunks"] = [{"chunk_no": c.chunk_no, "text": c.text} for c in chunks]
        return out

    # ---------------------------------------------------------- freshness

    def stats(self, *, today: date | None = None) -> dict[str, Any]:
        """Freshness and coverage: what the knowledge base holds and how recent it is."""
        today = today or datetime.now(UTC).date()
        month_ago, year_ago = today - timedelta(days=30), today - timedelta(days=365)
        live = idea_cards.c.duplicate_of.is_(None)
        with self.engine.connect() as conn:
            per_source = conn.execute(
                select(
                    idea_cards.c.source,
                    func.count(),
                    func.max(idea_cards.c.published_at),
                    func.max(idea_cards.c.fetched_at),
                    func.count().filter(idea_cards.c.published_at >= month_ago),
                    func.count().filter(idea_cards.c.published_at >= year_ago),
                )
                .where(live)
                .group_by(idea_cards.c.source)
            ).all()
            duplicates = conn.execute(
                select(func.count()).select_from(idea_cards).where(~live)
            ).scalar_one()
            chunk_count = conn.execute(select(func.count()).select_from(card_chunks)).scalar_one()
            niches = conn.execute(
                text(
                    "SELECT tag, count(*) AS n FROM idea_cards, "
                    "jsonb_array_elements_text(niche_tags) AS tag "
                    "WHERE duplicate_of IS NULL GROUP BY tag ORDER BY n DESC, tag LIMIT 25"
                )
            ).all()
            untagged = conn.execute(
                text(
                    "SELECT count(*) FROM idea_cards WHERE duplicate_of IS NULL "
                    "AND jsonb_array_length(niche_tags) = 0"
                )
            ).scalar_one()
            last_run = conn.execute(
                select(ingest_runs).order_by(ingest_runs.c.id.desc()).limit(1)
            ).first()
        total = sum(r[1] for r in per_source)
        return {
            "cards": total,
            "duplicates": int(duplicates),
            "chunks": int(chunk_count),
            "by_source": {
                r[0]: {
                    "cards": r[1],
                    "newest_published": r[2].isoformat() if r[2] else None,
                    "last_fetched": r[3].isoformat() if r[3] else None,
                    "published_last_30_days": r[4],
                    "published_last_365_days": r[5],
                }
                for r in per_source
            },
            "niche_coverage": {
                "tagged_share": round(1 - int(untagged) / total, 3) if total else 0.0,
                "top": {r.tag: r.n for r in niches},
            },
            "last_ingest": None
            if last_run is None
            else {
                k: (v.isoformat() if isinstance(v, datetime) else v)
                for k, v in last_run._mapping.items()
            },
        }
