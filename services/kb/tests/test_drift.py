"""Drift report on real Postgres: stale sources, fewer new items, verdict shares."""

from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import Engine

from ideagate_common.schemas import Source
from kb_service.drift import drift_report
from kb_service.ingest import Ingester
from kb_service.store import KbStore

from .conftest import add_raw, item


def _ingest(engine: Engine, ingester: Ingester) -> None:
    old = datetime(2026, 10, 20, tzinfo=UTC)  # in the previous 30-day window
    new = datetime(2026, 11, 20, tzinfo=UTC)  # in the last 30 days
    text = "a tool for clinics"
    hn = [item(Source.HN, str(i), f"Story {i}", text, published=old) for i in range(4)]
    add_raw(
        engine,
        [
            *hn,
            item(Source.HN, "9", "Story 9", text, published=new),
            item(Source.GITHUB, "o/r", "o/r", "A CLI", published=new),
            item(Source.YC, "acme", "Acme", "Payroll for clinics", published=new),
        ],
    )
    assert ingester.run().ok


def test_fresh_sources_but_fewer_new_items(
    engine: Engine, ingester: Ingester, store: KbStore
) -> None:
    _ingest(engine, ingester)
    report = drift_report(store, today=date(2026, 12, 4))  # fetched on 2026-12-03

    assert all(f["age_days"] == 1 for f in report["freshness"].values())
    assert report["coverage"]["hn"] == {"new_last_30_days": 1, "new_previous_30_days": 4}
    assert report["alerts"] == ["hn: 1 new items, down from 4"]
    assert report["drift"] is True
    assert report["verdicts"]["count_last_30_days"] == 0  # no verdicts yet: no verdict alert


def test_a_source_not_fetched_for_too_long_is_stale(
    engine: Engine, ingester: Ingester, store: KbStore
) -> None:
    _ingest(engine, ingester)
    report = drift_report(store, today=date(2026, 12, 20))
    stale = [a for a in report["alerts"] if "not fetched" in a]
    assert stale == ["hn: not fetched for 17 days", "github: not fetched for 17 days",
                     "yc: not fetched for 17 days"]  # fmt: skip


def test_an_empty_knowledge_base_reports_every_source_missing(store: KbStore) -> None:
    report = drift_report(store, today=date(2026, 12, 4))
    assert report["cards"] == 0
    assert [a.split(":")[0] for a in report["alerts"]] == ["hn", "github", "yc"]
