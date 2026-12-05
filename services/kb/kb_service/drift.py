"""Drift report (M13), written after each ingestion and served at GET /drift.

Three questions, each compared with the 30 days before so the report needs no stored state:
- freshness: has every source been fetched recently (its CronJob still works)?
- coverage: are about as many new items arriving per source as in the previous 30 days,
  and are cards still being tagged with a niche?
- verdict distribution: has the share of GO / PIVOT / NO-GO / INSUFFICIENT_EVIDENCE moved?
  A large shift with unchanged rules means the inputs (evidence, scores) drifted.
Each finding becomes a plain-language alert; no alert means no drift found.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import text

from .store import KbStore

# Expected gap between fetches: the scout CronJobs run every 6 h (HN), daily (GitHub) and
# weekly (YC); a source is stale after twice its schedule.
STALE_AFTER_DAYS = {"hn": 2, "github": 3, "yc": 14}
WINDOW_DAYS = 30
ARRIVAL_DROP = 0.5  # fewer than half the previous window's new items
VERDICT_SHIFT = 0.15  # a verdict's share moved by more than 15 points
MIN_TAGGED_SHARE = 0.7

_VERDICTS = text(
    "SELECT verdict, count(*) FILTER (WHERE created_at >= :mid) AS recent, "
    "count(*) FILTER (WHERE created_at < :mid) AS before "
    "FROM verdicts WHERE created_at >= :start GROUP BY verdict"
)
_ARRIVALS = text(
    "SELECT source, count(*) FILTER (WHERE published_at >= :mid) AS recent, "
    "count(*) FILTER (WHERE published_at < :mid) AS before "
    "FROM idea_cards WHERE duplicate_of IS NULL AND published_at >= :start "
    "AND published_at < :today GROUP BY source"
)


def _shares(counts: dict[str, int]) -> dict[str, float]:
    total = sum(counts.values())
    return {k: round(v / total, 3) for k, v in counts.items()} if total else {}


def drift_report(store: KbStore, *, today: date | None = None) -> dict[str, Any]:
    today = today or datetime.now(UTC).date()
    mid, start = today - timedelta(days=WINDOW_DAYS), today - timedelta(days=2 * WINDOW_DAYS)
    stats = store.stats(today=today)
    alerts: list[str] = []

    freshness: dict[str, Any] = {}
    for source, limit in STALE_AFTER_DAYS.items():
        last = stats["by_source"].get(source, {}).get("last_fetched")
        age = (today - date.fromisoformat(last)).days if last else None
        freshness[source] = {"last_fetched": last, "age_days": age, "stale_after_days": limit}
        if age is None or age > limit:
            alerts.append(f"{source}: not fetched for {age if age is not None else 'ever'} days")

    with store.engine.connect() as conn:
        arrivals = conn.execute(_ARRIVALS, {"mid": mid, "start": start, "today": today}).all()
        verdict_rows = conn.execute(
            _VERDICTS,
            {
                "mid": datetime.combine(mid, datetime.min.time(), UTC),
                "start": datetime.combine(start, datetime.min.time(), UTC),
            },
        ).all()

    coverage: dict[str, Any] = {"tagged_share": stats["niche_coverage"]["tagged_share"]}
    for row in arrivals:
        coverage[row.source] = {"new_last_30_days": row.recent, "new_previous_30_days": row.before}
        if row.before and row.recent < ARRIVAL_DROP * row.before:
            alerts.append(f"{row.source}: {row.recent} new items, down from {row.before}")
    if stats["cards"] and coverage["tagged_share"] < MIN_TAGGED_SHARE:
        alerts.append(f"only {coverage['tagged_share']:.0%} of cards have a niche tag")

    recent = _shares({r.verdict: r.recent for r in verdict_rows})
    before = _shares({r.verdict: r.before for r in verdict_rows})
    for label in sorted(set(recent) | set(before)):
        moved = recent.get(label, 0.0) - before.get(label, 0.0)
        if recent and before and abs(moved) > VERDICT_SHIFT:
            alerts.append(f"{label}: share of verdicts moved {moved:+.0%}")

    return {
        "date": today.isoformat(),
        "window_days": WINDOW_DAYS,
        "cards": stats["cards"],
        "freshness": freshness,
        "coverage": coverage,
        "verdicts": {
            "last_30_days": recent,
            "previous_30_days": before,
            "count_last_30_days": sum(r.recent for r in verdict_rows),
        },
        "alerts": alerts,
        "drift": bool(alerts),
    }
