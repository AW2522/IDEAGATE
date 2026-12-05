"""Niche and trend analysis (M7): niches, the card -> niche map, monthly series, gaps
and analysis runs (Guide Figure 1: `niches`, `niche_stats`).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-04
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.types import UserDefinedType

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)
EMBEDDING_DIM = 384  # same space as the card chunks (ADR 0008)


class Vector(UserDefinedType[list[float]]):
    cache_ok = True

    def __init__(self, dim: int) -> None:
        self.dim = dim

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({self.dim})"


def upgrade() -> None:
    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("started_at", TS, nullable=False),
        sa.Column("finished_at", TS, nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("config_version", sa.String(32), nullable=False),
        sa.Column("cards", sa.Integer, nullable=False),
        sa.Column("k", sa.Integer, nullable=False),
        sa.Column("silhouette", sa.Float, nullable=True),
        sa.Column("niches_kept", sa.Integer, nullable=False),
        sa.Column("niches_new", sa.Integer, nullable=False),
        sa.Column("niches_retired", sa.Integer, nullable=False),
        sa.Column("gaps", sa.Integer, nullable=False),
        sa.Column("error", sa.Text, nullable=True),
    )
    op.create_table(
        "niches",
        sa.Column("id", sa.String(16), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("keywords", JSON, nullable=False),
        sa.Column("size", sa.Integer, nullable=False),
        sa.Column("trend", sa.String(16), nullable=False),
        sa.Column("trend_slope", sa.Float, nullable=False),
        sa.Column("growth", sa.Float, nullable=False),
        sa.Column("centroid", Vector(EMBEDDING_DIM), nullable=False),
        sa.Column("active", sa.Integer, nullable=False),
        sa.Column("run_id", sa.Integer, sa.ForeignKey("analysis_runs.id"), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
    )
    op.create_index("ix_niches_active", "niches", ["active"])
    op.create_table(
        "card_niches",
        sa.Column(
            "card_id",
            sa.String(32),
            sa.ForeignKey("idea_cards.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("niche_id", sa.String(16), sa.ForeignKey("niches.id"), nullable=False),
        sa.Column("similarity", sa.Float, nullable=False),
    )
    op.create_index("ix_card_niches_niche_id", "card_niches", ["niche_id"])
    op.create_table(
        "niche_stats",
        sa.Column("niche_id", sa.String(16), sa.ForeignKey("niches.id"), primary_key=True),
        sa.Column("month", sa.Date, primary_key=True),
        sa.Column("launches", sa.Integer, nullable=False),
        sa.Column("mentions", sa.Integer, nullable=False),
        sa.Column("share", sa.Float, nullable=False),
    )
    op.create_table(
        "niche_gaps",
        sa.Column("niche_id", sa.String(16), sa.ForeignKey("niches.id"), primary_key=True),
        sa.Column("rank", sa.Integer, nullable=False),
        sa.Column("score", sa.Float, nullable=False),
        sa.Column("demand", sa.Float, nullable=False),
        sa.Column("supply", sa.Integer, nullable=False),
        sa.Column("growth", sa.Float, nullable=False),
        sa.Column("evidence_ids", JSON, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("run_id", sa.Integer, sa.ForeignKey("analysis_runs.id"), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("niche_gaps")
    op.drop_table("niche_stats")
    op.drop_table("card_niches")
    op.drop_table("niches")
    op.drop_table("analysis_runs")
