"""Monthly series, trends and gaps per niche (M7). Pure functions over plain records.

Why shares and not counts: the scouts read recent Hacker News much more deeply than old
Hacker News, so raw counts grow for every niche. A niche's share of each source's
launches in a month cancels that collection bias: a niche is rising only if it takes a
growing part of what each source launched.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from statistics import median

from ideagate_common.schemas import Trend

from .config import Gaps, Trends


@dataclass(frozen=True)
class CardFacts:
    """What the analysis needs to know about one card."""

    card_id: str
    niche_id: str
    source: str
    published: date | None
    attention: float  # hn: points + comments; github: stars; yc: 0 (no public signal)


@dataclass(frozen=True)
class Month:
    month: date
    launches: int
    mentions: int
    share: float


@dataclass
class NicheTrend:
    niche_id: str
    months: list[Month]
    trend: Trend
    slope: float  # change in share per month, relative to the mean share in the window
    growth: float  # slope x (window - 1): about the relative change over the window
    recent_products: int  # cards published in the supply window


@dataclass(frozen=True)
class Gap:
    niche_id: str
    score: float
    demand: float
    supply: int
    growth: float
    evidence_card_ids: list[str] = field(default_factory=list)
    reason: str = ""


def month_start(d: date) -> date:
    return d.replace(day=1)


def add_months(d: date, n: int) -> date:
    total = d.year * 12 + (d.month - 1) + n
    return date(total // 12, total % 12 + 1, 1)


def last_complete_month(today: date) -> date:
    return add_months(month_start(today), -1)


def _slope(values: Sequence[float]) -> float:
    """Least-squares slope of values against 0, 1, 2, ..."""
    n = len(values)
    if n < 2:
        return 0.0
    mean_x = (n - 1) / 2
    mean_y = sum(values) / n
    num = sum((i - mean_x) * (v - mean_y) for i, v in enumerate(values))
    den = sum((i - mean_x) ** 2 for i in range(n))
    return num / den


def _percentile_ranks(values: Mapping[str, float]) -> dict[str, float]:
    """Each key's rank in 0..1 (ties share the average rank); one value gives 0.5."""
    if not values:
        return {}
    if len(values) == 1:
        return dict.fromkeys(values, 0.5)
    ordered = sorted(values.values())
    n = len(ordered)
    ranks: dict[str, float] = {}
    for key, value in values.items():
        below = sum(1 for v in ordered if v < value)
        equal = sum(1 for v in ordered if v == value)
        ranks[key] = (below + (equal - 1) / 2) / (n - 1)
    return ranks


def niche_trends(
    facts: Iterable[CardFacts], niche_ids: Sequence[str], cfg: Trends, gaps_cfg: Gaps, today: date
) -> dict[str, NicheTrend]:
    """Monthly series for the last `history_months` complete months, and a trend label."""
    end = last_complete_month(today)
    months = [add_months(end, -i) for i in range(cfg.history_months - 1, -1, -1)]
    window = months[-cfg.window_months :]
    supply_from = add_months(end, -(gaps_cfg.supply_months - 1))

    counts: dict[tuple[str, date, str], int] = defaultdict(int)  # niche, month, source
    totals: dict[tuple[date, str], int] = defaultdict(int)  # month, source
    mentions: dict[tuple[str, date], float] = defaultdict(float)
    recent: dict[str, int] = defaultdict(int)
    sources: set[str] = set()
    for f in facts:
        if f.published is None:
            continue
        m = month_start(f.published)
        if m >= supply_from and m <= end:
            recent[f.niche_id] += 1
        counts[(f.niche_id, m, f.source)] += 1
        totals[(m, f.source)] += 1
        sources.add(f.source)
        if f.source == "hn":
            mentions[(f.niche_id, m)] += f.attention

    def share(niche: str, m: date) -> tuple[float, bool]:
        """Mean of the niche's share over the sources with enough cards that month.
        The flag says whether any source qualified (only those months count for trends)."""
        parts = [
            counts[(niche, m, s)] / totals[(m, s)]
            for s in sorted(sources)
            if totals[(m, s)] >= cfg.min_source_month
        ]
        if parts:
            return sum(parts) / len(parts), True
        all_total = sum(totals[(m, s)] for s in sources)
        own = sum(counts[(niche, m, s)] for s in sources)
        return (own / all_total if all_total else 0.0), False

    result: dict[str, NicheTrend] = {}
    for niche in niche_ids:
        series = []
        for m in months:
            value, _ = share(niche, m)
            series.append(
                Month(
                    month=m,
                    launches=sum(counts[(niche, m, s)] for s in sources),
                    mentions=round(mentions[(niche, m)]),
                    share=round(value, 6),
                )
            )
        window_shares = [v for v, ok in (share(niche, m) for m in window) if ok]
        mean_share = sum(window_shares) / len(window_shares) if window_shares else 0.0
        slope = _slope(window_shares) / mean_share if mean_share > 0 else 0.0
        result[niche] = NicheTrend(
            niche_id=niche,
            months=series,
            trend=Trend.FLAT,
            slope=round(slope, 4),
            growth=round(slope * (cfg.window_months - 1), 4),
            recent_products=recent[niche],
        )

    # Saturated: among the niches with the most recent products, and not rising.
    if result:
        supply = sorted(t.recent_products for t in result.values())
        cut = supply[min(len(supply) - 1, int(cfg.saturated_percentile * len(supply)))]
        for t in result.values():
            if t.slope >= cfg.rising_slope:
                t.trend = Trend.RISING
            elif t.recent_products >= cut and t.recent_products > 0:
                t.trend = Trend.SATURATED
    return result


def find_gaps(
    facts: Sequence[CardFacts],
    trends: Mapping[str, NicheTrend],
    names: Mapping[str, str],
    cfg: Gaps,
    today: date,
) -> list[Gap]:
    """Niches where attention per product is high, the share is growing, and there are
    few products. Every gap cites the cards with the most attention as evidence."""
    end = last_complete_month(today)
    since = add_months(end, -(cfg.supply_months - 1))
    by_niche: dict[str, list[CardFacts]] = defaultdict(list)
    for f in facts:
        if f.published is not None and since <= month_start(f.published) <= end:
            by_niche[f.niche_id].append(f)

    # Demand: median attention per product, per signal source, as a rank among niches.
    demand_parts: dict[str, list[float]] = defaultdict(list)
    medians: dict[str, dict[str, float]] = defaultdict(dict)
    for source in ("hn", "github"):
        values = {
            niche: float(median(f.attention for f in cards if f.source == source))
            for niche, cards in by_niche.items()
            if sum(1 for f in cards if f.source == source) >= cfg.min_signal_cards
        }
        for niche, value in values.items():
            medians[niche][source] = value
        for niche, rank in _percentile_ranks(values).items():
            demand_parts[niche].append(rank)
    demand = {n: sum(p) / len(p) for n, p in demand_parts.items()}
    supply_rank = _percentile_ranks({n: float(t.recent_products) for n, t in trends.items()})
    growth_rank = _percentile_ranks({n: t.growth for n, t in trends.items()})

    gaps: list[Gap] = []
    for niche, d in demand.items():
        t = trends.get(niche)
        if t is None:
            continue
        score = round((d + growth_rank[niche]) / 2 - supply_rank[niche], 4)
        if score < cfg.min_score:
            continue
        evidence = sorted(
            (f for f in by_niche[niche] if f.source in ("hn", "github")),
            key=lambda f: (-f.attention, f.card_id),
        )[: cfg.evidence]
        signals = ", ".join(
            f"median {v:.0f} {'HN points + comments' if s == 'hn' else 'GitHub stars'}"
            for s, v in sorted(medians[niche].items())
        )
        reason = (
            f"{names.get(niche, niche)}: {signals} per product (demand rank {d:.0%} of "
            f"niches); {t.recent_products} products in {cfg.supply_months} months "
            f"(supply rank {supply_rank[niche]:.0%}); share {t.growth:+.0%} over the trend window."
        )
        gaps.append(
            Gap(
                niche_id=niche,
                score=score,
                demand=round(d, 4),
                supply=t.recent_products,
                growth=t.growth,
                evidence_card_ids=[f.card_id for f in evidence],
                reason=reason,
            )
        )
    gaps = [g for g in gaps if g.evidence_card_ids]
    gaps.sort(key=lambda g: (-g.score, g.niche_id))
    return gaps[: cfg.max_gaps]
