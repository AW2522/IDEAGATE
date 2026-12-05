"""Monthly series, trend labels and gaps on hand-made card facts."""

from __future__ import annotations

from datetime import date

import pytest

from analyst_service.config import load_config
from analyst_service.trends import (
    CardFacts,
    add_months,
    find_gaps,
    last_complete_month,
    niche_trends,
)
from ideagate_common.schemas import Trend

CFG = load_config()
TODAY = date(2026, 12, 4)  # last complete month: November 2026
WINDOW = [date(2026, m, 1) for m in range(6, 12)]  # June .. November


def cards(niche: str, source: str, month: date, n: int, attention: float = 0.0) -> list[CardFacts]:
    return [
        CardFacts(
            f"card_{niche}{source}{month:%Y%m}{i}", niche, source, month.replace(day=10), attention
        )
        for i in range(n)
    ]


def test_month_helpers() -> None:
    assert last_complete_month(date(2026, 1, 15)) == date(2025, 12, 1)
    assert add_months(date(2026, 11, 1), 3) == date(2027, 2, 1)
    assert add_months(date(2026, 1, 1), -13) == date(2024, 12, 1)


def test_rising_flat_and_saturated() -> None:
    facts: list[CardFacts] = []
    for i, m in enumerate(WINDOW):
        facts += cards("a", "yc", m, 2 + 2 * i)  # growing share
        facts += cards("b", "yc", m, 24 - 2 * i)  # most products, shrinking share
        facts += cards("c", "yc", m, 4)  # steady and small
    trends = niche_trends(facts, ["a", "b", "c"], CFG.trends, CFG.gaps, TODAY)
    assert trends["a"].trend is Trend.RISING
    assert trends["a"].growth > 0.5
    assert trends["b"].trend is Trend.SATURATED
    assert trends["c"].trend is Trend.FLAT
    assert len(trends["a"].months) == CFG.trends.history_months
    last = trends["a"].months[-1]
    assert last.month == date(2026, 11, 1) and last.launches == 12
    assert last.share == pytest.approx(12 / 30)


def test_collection_bias_does_not_look_like_growth() -> None:
    """More HN items each month (deeper scouting), same niche shares: no trend."""
    facts: list[CardFacts] = []
    for i, m in enumerate(WINDOW):
        n = 15 * (i + 1)
        facts += cards("a", "hn", m, n, attention=5)
        facts += cards("b", "hn", m, 2 * n, attention=5)
    trends = niche_trends(facts, ["a", "b"], CFG.trends, CFG.gaps, TODAY)
    assert trends["a"].slope == pytest.approx(0, abs=1e-9)
    assert trends["a"].trend is not Trend.RISING
    assert trends["a"].months[-1].mentions == 90 * 5


def test_months_with_too_few_cards_do_not_count_for_the_trend() -> None:
    facts = cards("a", "yc", WINDOW[-1], 3) + cards("b", "yc", WINDOW[-1], 1)
    trends = niche_trends(facts, ["a", "b"], CFG.trends, CFG.gaps, TODAY)
    assert trends["a"].slope == 0  # only 4 cards: below min_source_month
    assert trends["a"].months[-1].share == pytest.approx(0.75)  # still shown in the series


def test_cards_without_dates_or_outside_the_history_are_ignored() -> None:
    facts = [CardFacts("card_x", "a", "yc", None, 0.0)] + cards("a", "yc", date(2020, 1, 1), 5)
    trends = niche_trends(facts, ["a"], CFG.trends, CFG.gaps, TODAY)
    assert sum(m.launches for m in trends["a"].months) == 0
    assert trends["a"].recent_products == 0


def _gap_world() -> list[CardFacts]:
    facts: list[CardFacts] = []
    for i, m in enumerate(WINDOW):
        facts += cards("gap", "hn", m, 3 + i, attention=200)  # few, loved, growing
        facts += cards("busy", "hn", m, 15, attention=5)  # many, ignored
        facts += cards("busy", "yc", m, 20)
        facts += cards("mid", "hn", m, 5, attention=40)
    return facts


def test_gap_is_high_demand_low_supply_with_evidence() -> None:
    facts = _gap_world()
    trends = niche_trends(facts, ["gap", "busy", "mid"], CFG.trends, CFG.gaps, TODAY)
    names = {"gap": "the gap", "busy": "busy", "mid": "mid"}
    gaps = find_gaps(facts, trends, names, CFG.gaps, TODAY)
    assert [g.niche_id for g in gaps][:1] == ["gap"]
    assert "busy" not in {g.niche_id for g in gaps}
    top = gaps[0]
    assert top.demand == 1.0
    assert len(top.evidence_card_ids) == CFG.gaps.evidence
    assert all(c.startswith("card_gaphn") for c in top.evidence_card_ids)
    assert "the gap" in top.reason and "HN points + comments" in top.reason


def test_no_gap_without_a_demand_signal() -> None:
    """YC companies carry no public attention signal: a YC-only niche is never a gap,
    because a gap must cite evidence of demand."""
    facts: list[CardFacts] = []
    for m in WINDOW:
        facts += cards("quiet", "yc", m, 1)
        facts += cards("busy", "yc", m, 30)
    trends = niche_trends(facts, ["quiet", "busy"], CFG.trends, CFG.gaps, TODAY)
    assert find_gaps(facts, trends, {}, CFG.gaps, TODAY) == []
