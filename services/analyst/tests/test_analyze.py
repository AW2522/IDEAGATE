"""A full analysis run on Postgres: clusters, names, stable ids, series, gaps, failures."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import Engine, text

from analyst_service.analyze import Analyst
from analyst_service.config import AnalystConfig, load_config
from analyst_service.store import AnalystStore

from .conftest import TOPICS, seed_cards

TODAY = date(2026, 12, 4)


def small_config() -> AnalystConfig:
    """The real config with ranges that suit 90 test cards."""
    cfg = load_config()
    return cfg.model_copy(
        update={
            "clustering": cfg.clustering.model_copy(
                update={"k_min": 2, "k_max": 6, "k_step": 1, "silhouette_sample": 200}
            ),
            "trends": cfg.trends.model_copy(update={"min_source_month": 5}),
        }
    )


def scalar(engine: Engine, sql: str) -> object:
    with engine.connect() as conn:
        return conn.execute(text(sql)).scalar_one()


def test_run_finds_named_niches_series_and_gaps(engine: Engine, store: AnalystStore) -> None:
    ids = seed_cards(engine)
    report = Analyst(store, small_config()).run(today=TODAY)

    assert report.cards == 90 and report.k == 3 and report.error is None
    assert report.niches_new == 3 and report.niches_kept == 0
    niches = store.list_niches()
    assert sorted(n["size"] for n in niches) == [30, 30, 30]
    # Each niche's name uses words of its topic.
    for n in niches:
        assert any(set(n["name"].split(" / ")) & set(words.split()) for words in TOPICS.values())
    # Every card of a topic is in the same niche.
    for topic_ids in ids.values():
        assert len(set(store.niches_of_cards(topic_ids).values())) == 1

    detail = store.niche(niches[0]["id"])
    assert detail is not None
    assert len(detail["months"]) == small_config().trends.history_months
    assert detail["months"][-1]["month"] == date(2026, 11, 1)
    assert sum(m["launches"] for m in detail["months"]) == 30
    assert len(detail["example_cards"]) == 5

    gaps = store.gaps(10)
    assert gaps, "the loved, small-ish invoices niche should be a gap"
    invoices = store.niches_of_cards(ids["invoices"][:1])[ids["invoices"][0]]
    assert gaps[0]["niche_id"] == invoices
    for eid in gaps[0]["evidence_ids"]:
        card_id, chunk = eid.split("#c")
        assert card_id in ids["invoices"] and chunk == "0"
    assert scalar(engine, "SELECT status FROM analysis_runs") == "ok"


def test_rerun_keeps_niche_ids(engine: Engine, store: AnalystStore) -> None:
    seed_cards(engine)
    analyst = Analyst(store, small_config())
    analyst.run(today=TODAY)
    first = {n["id"] for n in store.list_niches()}
    report = analyst.run(today=TODAY)
    assert {n["id"] for n in store.list_niches()} == first
    assert (report.niches_kept, report.niches_new, report.niches_retired) == (3, 0, 0)


def test_a_vanished_topic_is_retired_but_still_readable(
    engine: Engine, store: AnalystStore
) -> None:
    ids = seed_cards(engine)
    analyst = Analyst(store, small_config())
    analyst.run(today=TODAY)
    devops = store.niches_of_cards(ids["devops"][:1])[ids["devops"][0]]
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM idea_cards WHERE id LIKE 'card_dev%'"))
    report = analyst.run(today=TODAY)
    assert report.k == 2 and report.niches_retired == 1 and report.niches_kept == 2
    assert devops not in {n["id"] for n in store.list_niches()}
    retired = store.niche(devops)
    assert retired is not None and retired["months"] == []


def test_failed_run_is_recorded_and_keeps_the_previous_result(
    engine: Engine, store: AnalystStore
) -> None:
    seed_cards(engine)
    analyst = Analyst(store, small_config())
    analyst.run(today=TODAY)
    before = store.list_niches()
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM idea_cards"))
    with pytest.raises(ValueError, match="cards"):
        analyst.run(today=TODAY)
    assert store.list_niches() == before
    assert scalar(engine, "SELECT status FROM analysis_runs ORDER BY id DESC LIMIT 1") == "failed"
    assert store.last_run() is not None  # the last good run is still reported


def test_duplicates_are_left_out(engine: Engine, store: AnalystStore) -> None:
    ids = seed_cards(engine)
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE idea_cards SET duplicate_of = :d WHERE id = :c"),
            {"d": ids["tutoring"][0], "c": ids["tutoring"][1]},
        )
    report = Analyst(store, small_config()).run(today=TODAY)
    assert report.cards == 89
    assert ids["tutoring"][1] not in store.niches_of_cards(ids["tutoring"])
