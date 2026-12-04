"""The knowledge base mirrors M2's tables: its columns must exist in M2's models (which
the migration test ties to the real migration)."""

from __future__ import annotations

import pytest

from kb_service.store import metadata
from profile_service.models import Base


@pytest.mark.parametrize("table", sorted(metadata.tables))
def test_mirror_columns_exist_in_m2(table: str) -> None:
    mirror = metadata.tables[table]
    model = Base.metadata.tables[table]
    assert set(mirror.columns.keys()) <= set(model.columns.keys())
    for name, column in mirror.columns.items():
        assert column.primary_key == model.columns[name].primary_key, name


def test_full_mirror_of_the_knowledge_base_tables() -> None:
    for table in ("idea_cards", "card_chunks", "ingest_runs"):
        assert set(metadata.tables[table].columns.keys()) == set(
            Base.metadata.tables[table].columns.keys()
        )
