"""The `raw_items` table: every item the scouts found, one row per (source, source id).

The table is created by M2's Alembic migration 0002 (one migration history for the shared
database, ADR 0001); this module only mirrors its columns. Saving is an upsert: an item
seen again updates its row (title, payload, last_seen_at, seen_count + 1) instead of
adding a duplicate, so re-running a scout is always safe.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Engine,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    func,
    select,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.dialects.postgresql import JSONB

from ideagate_common.schemas import SourceItem

metadata = MetaData()
# JSONB on Postgres (as in M2's model), plain JSON on SQLite in tests.
JsonType = JSON().with_variant(JSONB(), "postgresql")  # type: ignore[no-untyped-call]

# Mirrors services/profiles/migrations/versions/0002_raw_items.py.
raw_items = Table(
    "raw_items",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("source", String(16), nullable=False),
    Column("external_id", String(128), nullable=False),
    Column("title", String(500), nullable=False),
    Column("url", String(2000), nullable=False),
    Column("payload", JsonType, nullable=False),
    Column("first_seen_at", DateTime(timezone=True), nullable=False),
    Column("last_seen_at", DateTime(timezone=True), nullable=False),
    Column("seen_count", Integer, nullable=False),
    UniqueConstraint("source", "external_id"),
)

CHUNK = 500  # rows per statement: well under the bind-parameter limits of both databases


@dataclass(frozen=True)
class Saved:
    new: int
    updated: int


class RawItemStore:
    def __init__(self, engine: Engine) -> None:
        dialect = engine.dialect.name
        if dialect not in ("postgresql", "sqlite"):
            raise ValueError(f"unsupported database {dialect}")
        self.engine = engine

    def save(self, items: Sequence[SourceItem]) -> Saved:
        """Insert new items and update known ones, in one transaction."""
        unique = {(i.source.value, i.external_id): i for i in items}  # last one wins
        if not unique:
            return Saved(0, 0)
        now = datetime.now(UTC)
        rows = [
            {
                "source": source,
                "external_id": external_id,
                "title": item.title,
                "url": item.url,
                "payload": item.model_dump(mode="json"),
                "first_seen_at": now,
                "last_seen_at": now,
                "seen_count": 1,
            }
            for (source, external_id), item in unique.items()
        ]
        with self.engine.begin() as conn:
            known = 0
            for start in range(0, len(rows), CHUNK):
                chunk = rows[start : start + CHUNK]
                known += self._count_known(conn, chunk)
                conn.execute(self._upsert(chunk))
        return Saved(new=len(rows) - known, updated=known)

    def counts(self) -> dict[str, int]:
        query = select(raw_items.c.source, func.count()).group_by(raw_items.c.source)
        with self.engine.connect() as conn:
            return {source: int(n) for source, n in conn.execute(query)}

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _count_known(conn: Any, chunk: list[dict[str, Any]]) -> int:
        known = 0
        for source in {r["source"] for r in chunk}:
            ids = [r["external_id"] for r in chunk if r["source"] == source]
            query = (
                select(func.count())
                .select_from(raw_items)
                .where(raw_items.c.source == source, raw_items.c.external_id.in_(ids))
            )
            known += int(conn.execute(query).scalar_one())
        return known

    def _upsert(self, chunk: list[dict[str, Any]]) -> Any:
        """INSERT ... ON CONFLICT (source, external_id) DO UPDATE: both Postgres and SQLite
        support it, so tests on SQLite run the same statement shape as production."""
        dialect = postgresql if self.engine.dialect.name == "postgresql" else sqlite
        stmt = dialect.insert(raw_items).values(chunk)
        return stmt.on_conflict_do_update(
            index_elements=["source", "external_id"],
            set_={
                "title": stmt.excluded.title,
                "url": stmt.excluded.url,
                "payload": stmt.excluded.payload,
                "last_seen_at": stmt.excluded.last_seen_at,
                "seen_count": raw_items.c.seen_count + 1,
            },
        )
