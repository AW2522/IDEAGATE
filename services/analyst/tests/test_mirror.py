"""The analyst mirrors M2's niche tables: same columns and primary keys."""

from __future__ import annotations

import pytest

from analyst_service.store import metadata
from profile_service.models import Base


@pytest.mark.parametrize("table", sorted(metadata.tables))
def test_mirror_matches_m2(table: str) -> None:
    mirror = metadata.tables[table]
    model = Base.metadata.tables[table]
    assert set(mirror.columns.keys()) == set(model.columns.keys())
    for name, column in mirror.columns.items():
        assert column.primary_key == model.columns[name].primary_key, name
