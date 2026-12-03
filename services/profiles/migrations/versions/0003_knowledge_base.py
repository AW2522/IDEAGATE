"""Knowledge base (M6/M6i): idea cards, their searchable chunks, and ingestion runs.

On Postgres this also enables pgvector and adds the two search indexes: HNSW on the
embeddings (cosine) and GIN on the chunks' English full-text vectors. SQLite (unit tests)
gets the plain tables only.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-03
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import UserDefinedType

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)
EMBEDDING_DIM = 384  # bge-small-en-v1.5 (ADR 0008)


class Vector(UserDefinedType[list[float]]):
    cache_ok = True

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({self.dim})"


def _postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if _postgres():
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "idea_cards",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("external_id", sa.String(128), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("summary", sa.String(500), nullable=False),
        sa.Column("problem", sa.Text, nullable=False),
        sa.Column("customer", sa.Text, nullable=False),
        sa.Column("niche_tags", JSON, nullable=False),
        sa.Column("stage", sa.String(32), nullable=False),
        sa.Column("funding_usd", sa.Integer, nullable=True),
        sa.Column("url", sa.String(2000), nullable=False),
        sa.Column("url_key", sa.String(300), nullable=False),
        sa.Column("name_key", sa.String(200), nullable=True),
        sa.Column("published_at", sa.Date, nullable=True),
        sa.Column("fetched_at", sa.Date, nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("duplicate_of", sa.String(32), sa.ForeignKey("idea_cards.id"), nullable=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
        sa.UniqueConstraint("source", "external_id", name="uq_idea_cards_source_external_id"),
    )
    for column in ("url_key", "name_key", "published_at", "duplicate_of"):
        op.create_index(f"ix_idea_cards_{column}", "idea_cards", [column])

    op.create_table(
        "card_chunks",
        sa.Column(
            "card_id",
            sa.String(32),
            sa.ForeignKey("idea_cards.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("chunk_no", sa.Integer, primary_key=True),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("embedding", Vector(EMBEDDING_DIM), nullable=False),
    )
    if _postgres():
        op.execute(
            "CREATE INDEX ix_card_chunks_embedding ON card_chunks "
            "USING hnsw (embedding vector_cosine_ops)"
        )
        op.execute(
            "CREATE INDEX ix_card_chunks_fts ON card_chunks "
            "USING gin (to_tsvector('english', text))"
        )

    op.create_table(
        "ingest_runs",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("started_at", TS, nullable=False),
        sa.Column("finished_at", TS, nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("full", sa.Integer, nullable=False),
        sa.Column("raw_seen", sa.Integer, nullable=False),
        sa.Column("cards_new", sa.Integer, nullable=False),
        sa.Column("cards_updated", sa.Integer, nullable=False),
        sa.Column("cards_unchanged", sa.Integer, nullable=False),
        sa.Column("duplicates", sa.Integer, nullable=False),
        sa.Column("chunks_embedded", sa.Integer, nullable=False),
        sa.Column("error", sa.Text, nullable=True),
    )


def downgrade() -> None:
    op.drop_table("ingest_runs")
    op.drop_table("card_chunks")
    op.drop_table("idea_cards")
    # The vector extension stays: dropping it could break other users of the database.
