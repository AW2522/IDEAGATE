"""Ingestion (M6i) on real Postgres: cards, chunks, duplicates, repeatability."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, func, select

from ideagate_common.schemas import Source
from kb_service import ingest as ingest_module
from kb_service.ingest import Ingester
from kb_service.store import KbStore, card_chunks, idea_cards, ingest_runs

from .conftest import add_raw, item

LONG = " ".join(f"word{i}" for i in range(200))


def _cards(engine: Engine) -> dict[str, str | None]:
    with engine.connect() as conn:
        return {r.id: r.duplicate_of for r in conn.execute(select(idea_cards))}


def test_first_run_builds_cards_and_chunks(engine: Engine, ingester: Ingester) -> None:
    add_raw(
        engine,
        [
            item(Source.HN, "1", "Show HN: Atlas – maps", LONG),
            item(Source.GITHUB, "o/r", "o/r", "A CLI"),
            item(Source.YC, "acme", "Acme", "Payroll for clinics", tags=["Healthcare"]),
        ],
    )
    report = ingester.run()
    assert report.ok
    assert report.counts["raw_seen"] == 3 and report.counts["cards_new"] == 3
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(card_chunks)).scalar() == 4
        run = conn.execute(select(ingest_runs)).one()
    assert run.status == "ok" and run.cards_new == 3 and run.chunks_embedded == 4


def test_rerun_is_incremental_and_never_duplicates(engine: Engine, ingester: Ingester) -> None:
    first = datetime.now(UTC) - timedelta(hours=2)
    add_raw(engine, [item(Source.HN, str(i), f"Story {i}", "text") for i in range(5)], first)
    assert ingester.run().counts["cards_new"] == 5

    again = ingester.run()  # nothing seen since the last run started
    assert again.counts["raw_seen"] == 0

    # the scouts see two items again, one of them changed, and one new item
    add_raw(
        engine,
        [
            item(Source.HN, "0", "Story 0", "text"),
            item(Source.HN, "1", "Story 1", "new text"),
            item(Source.HN, "9", "Story 9", "text"),
        ],
    )
    third = ingester.run()
    assert third.counts == {
        **third.counts,
        "raw_seen": 3,
        "cards_unchanged": 1,
        "cards_updated": 1,
        "cards_new": 1,
    }
    assert len(_cards(engine)) == 6

    full = ingester.run(full=True)
    assert full.counts["raw_seen"] == 6 and full.counts["cards_unchanged"] == 6
    assert full.counts["chunks_embedded"] == 0
    assert len(_cards(engine)) == 6


def test_same_page_is_a_duplicate_of_the_first_card(engine: Engine, ingester: Ingester) -> None:
    add_raw(engine, [item(Source.HN, "1", "Show HN: Atlas", "maps", url="https://atlas.app/")])
    add_raw(
        engine, [item(Source.HN, "2", "Atlas maps for hikers", "x", url="http://www.atlas.app")]
    )
    report = ingester.run()
    cards = _cards(engine)
    assert report.counts["duplicates"] == 1
    from kb_service.cards import card_id

    assert cards[card_id("hn", "2")] == card_id("hn", "1")
    assert cards[card_id("hn", "1")] is None


def test_same_name_is_a_duplicate_only_with_similar_text(
    engine: Engine, ingester: Ingester
) -> None:
    from kb_service.cards import card_id

    text = "flashcards generated from lecture notes for students revising exams"
    add_raw(
        engine,
        [
            item(Source.GITHUB, "a/studybuddy", "a/studybuddy", text),
            item(Source.HN, "1", "Show HN: StudyBuddy", text),  # same product
            item(Source.HN, "2", "Show HN: StudyBuddy", "a game about cats in space"),
        ],
    )
    ingester.run()
    cards = _cards(engine)
    original = card_id("github", "a/studybuddy")
    assert cards[card_id("hn", "1")] == original
    assert cards[card_id("hn", "2")] is None


def test_failed_run_is_recorded_and_not_used_as_watermark(
    engine: Engine, store: KbStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_raw(engine, [item(Source.HN, "1", "Story", "text")])

    class Broken:
        name = "broken"

        def embed_passages(self, texts: object) -> list[list[float]]:
            raise RuntimeError("model crashed")

        def embed_query(self, text: str) -> list[float]:
            raise RuntimeError("model crashed")

    report = Ingester(store, Broken()).run()
    assert not report.ok and "model crashed" in (report.error or "")
    assert store.last_successful_start() is None
    with engine.connect() as conn:
        assert conn.execute(select(ingest_runs.c.status)).scalar() == "failed"


def test_cli_prints_report_and_exit_code(
    engine: Engine, pg_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from kb_service.inference import HashEmbedder

    add_raw(engine, [item(Source.HN, "1", "Story", "text")])
    monkeypatch.setenv("DATABASE_URL", pg_url)
    monkeypatch.setattr(ingest_module, "OnnxEmbedder", lambda *a, **k: HashEmbedder())
    assert ingest_module.main(["--full"]) == 0
    assert '"cards_new": 1' in capsys.readouterr().out


def test_stats_reports_freshness_and_coverage(
    engine: Engine, ingester: Ingester, store: KbStore
) -> None:
    add_raw(
        engine,
        [
            item(
                Source.HN,
                "1",
                "Show HN: Tutor",
                "tutoring for students",
                published=datetime(2026, 11, 20, tzinfo=UTC),
            ),
            item(
                Source.HN,
                "2",
                "Unrelated",
                "nothing here",
                published=datetime(2025, 1, 1, tzinfo=UTC),
            ),
            item(Source.YC, "x", "X", "payments", url="https://x.com"),
        ],
    )
    ingester.run()
    stats = store.stats(today=datetime(2026, 12, 3, tzinfo=UTC).date())
    assert stats["cards"] == 3 and stats["duplicates"] == 0
    hn = stats["by_source"]["hn"]
    assert hn["cards"] == 2 and hn["newest_published"] == "2026-11-20"
    assert hn["published_last_30_days"] == 1 and hn["published_last_365_days"] == 1
    assert stats["niche_coverage"]["tagged_share"] == round(2 / 3, 3)
    assert stats["niche_coverage"]["top"]["education"] == 1
    assert stats["last_ingest"]["status"] == "ok"
