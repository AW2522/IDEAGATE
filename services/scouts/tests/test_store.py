"""raw_items upserts, the mirror of M2's table, and snapshot files."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, select

from ideagate_common.schemas import Source
from profile_service.models import RawItem
from scout_service.snapshots import read_snapshot, write_snapshot
from scout_service.store import RawItemStore, raw_items

from .conftest import item


def test_mirror_matches_the_m2_model_and_migration() -> None:
    mirror = {c.name: (type(c.type).__name__, c.nullable) for c in raw_items.columns}
    model = {c.name: (type(c.type).__name__, c.nullable) for c in RawItem.__table__.columns}
    assert mirror.keys() == model.keys()
    for name in ("source", "external_id", "title", "url", "seen_count"):
        assert mirror[name][0] == model[name][0]


def test_upsert_adds_new_items_and_updates_known_ones(engine: Engine) -> None:
    store = RawItemStore(engine)
    first = store.save([item(Source.HN, "1"), item(Source.HN, "2"), item(Source.YC, "1")])
    assert (first.new, first.updated) == (3, 0)

    again = store.save([item(Source.HN, "1", title="renamed"), item(Source.HN, "3")])
    assert (again.new, again.updated) == (1, 1)

    with engine.connect() as conn:
        row = conn.execute(
            select(raw_items).where(raw_items.c.source == "hn", raw_items.c.external_id == "1")
        ).one()
    assert row.title == "renamed"
    assert row.payload["title"] == "renamed"
    assert row.seen_count == 2
    assert row.last_seen_at >= row.first_seen_at
    assert store.counts() == {"hn": 3, "yc": 1}  # "1" exists in two sources: two rows


def test_duplicates_in_one_batch_count_once(engine: Engine) -> None:
    saved = RawItemStore(engine).save([item(Source.HN, "7"), item(Source.HN, "7", "newer")])
    assert (saved.new, saved.updated) == (1, 0)


def test_large_batches_are_chunked(engine: Engine) -> None:
    store = RawItemStore(engine)
    many = [item(Source.YC, str(n)) for n in range(1_234)]
    assert store.save(many).new == 1_234
    assert store.save(many).updated == 1_234
    assert store.counts() == {"yc": 1_234}


def test_snapshot_round_trip_and_retention(tmp_path: Path) -> None:
    items = [item(Source.GITHUB, str(n)) for n in range(5)]
    paths = [
        write_snapshot(
            tmp_path, Source.GITHUB, items, keep=2, now=datetime(2026, 12, d, tzinfo=UTC)
        )
        for d in (1, 2, 3)
    ]
    assert read_snapshot(paths[-1]) == items
    left = sorted(p.name for p in (tmp_path / "github").iterdir())
    assert left == [paths[1].name, paths[2].name]  # the oldest was removed, nothing partial
