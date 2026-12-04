"""The niche and trend analysis run (M7), scheduled after each ingestion.

    python -m analyst_service.analyze

cards + embeddings -> choose k by silhouette -> spherical k-means -> names from the most
distinctive words -> keep old ids for niches that barely moved -> monthly series and
trend per niche -> gaps with evidence -> one transaction. Prints a JSON report; exit 1
on failure (the run is recorded as failed and the previous analysis stays in place).
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import create_engine

from .cluster import choose_k, match_ids, new_niche_id, normalise
from .config import AnalystConfig, load_config
from .naming import distinctive_words, niche_names
from .settings import Settings
from .store import AnalystStore, CardData, NicheRow
from .trends import find_gaps, niche_trends


@dataclass
class Report:
    run_id: int
    cards: int = 0
    k: int = 0
    silhouette: float | None = None
    silhouette_per_k: dict[int, float] = field(default_factory=dict)
    niches_kept: int = 0
    niches_new: int = 0
    niches_retired: int = 0
    gaps: int = 0
    trends: dict[str, int] = field(default_factory=dict)
    error: str | None = None


def _assign_ids(
    cards: CardData, labels: Sequence[int], k: int, matched: dict[int, str]
) -> list[str]:
    ids: list[str] = []
    used = set(matched.values())
    for c in range(k):
        if c in matched:
            ids.append(matched[c])
            continue
        members = [cid for cid, label in zip(cards.ids, labels, strict=True) if label == c]
        new_id = new_niche_id(members)
        salt = 0
        while new_id in used:  # practically never: two clusters with the same hash prefix
            salt += 1
            new_id = new_niche_id([*members, str(salt)])
        used.add(new_id)
        ids.append(new_id)
    return ids


class Analyst:
    def __init__(self, store: AnalystStore, config: AnalystConfig) -> None:
        self.store = store
        self.cfg = config

    def run(self, today: date | None = None) -> Report:
        today = today or datetime.now(UTC).date()
        report = Report(run_id=self.store.start_run(self.cfg.version))
        try:
            self._analyse(report, today)
        except Exception as exc:  # recorded, then re-raised for the exit code
            report.error = f"{type(exc).__name__}: {exc}"
            self.store.finish_run(report.run_id, self._counts(report), report.error)
            raise
        self.store.finish_run(report.run_id, self._counts(report), None)
        return report

    @staticmethod
    def _counts(r: Report) -> dict[str, Any]:
        return {
            "cards": r.cards,
            "k": r.k,
            "silhouette": r.silhouette,
            "niches_kept": r.niches_kept,
            "niches_new": r.niches_new,
            "niches_retired": r.niches_retired,
            "gaps": r.gaps,
        }

    def _analyse(self, report: Report, today: date) -> None:
        c = self.cfg.clustering
        cards = self.store.load_cards()
        report.cards = len(cards.ids)
        if report.cards < 2 * c.k_min:
            raise ValueError(f"only {report.cards} cards; at least {2 * c.k_min} are needed")

        x = normalise(cards.vectors)
        choice = choose_k(
            x,
            range(c.k_min, c.k_max + 1, c.k_step),
            seed=c.seed,
            restarts=c.restarts,
            max_iter=c.max_iter,
            sample=c.silhouette_sample,
        )
        k, clusters = choice.k, choice.clusters
        labels = [int(v) for v in clusters.labels]
        report.k, report.silhouette = k, round(choice.silhouette, 4)
        report.silhouette_per_k = choice.tried

        keywords = distinctive_words(
            cards.docs,
            labels,
            k,
            top=self.cfg.naming.keywords,
            min_cards=self.cfg.naming.min_cards,
        )
        names = niche_names(keywords, self.cfg.naming.words)

        matched = match_ids(
            clusters.centroids,
            self.store.active_centroids(),
            min_similarity=self.cfg.stable_ids.min_similarity,
        )
        ids = _assign_ids(cards, labels, k, matched)
        niche_of = [ids[label] for label in labels]

        facts = cards.facts(niche_of)
        trends = niche_trends(facts, ids, self.cfg.trends, self.cfg.gaps, today)
        sizes = [labels.count(i) for i in range(k)]
        rows = [
            NicheRow(
                id=ids[i],
                name=names[i],
                keywords=keywords[i],
                size=sizes[i],
                centroid=[float(v) for v in clusters.centroids[i]],
                trend=trends[ids[i]],
            )
            for i in range(k)
        ]
        gaps = find_gaps(facts, trends, dict(zip(ids, names, strict=True)), self.cfg.gaps, today)
        assignments = [
            (card_id, niche, round(float(sim), 4))
            for card_id, niche, sim in zip(cards.ids, niche_of, clusters.similarity, strict=True)
        ]
        report.niches_retired = self.store.save(report.run_id, rows, assignments, gaps)
        report.niches_kept = len(matched)
        report.niches_new = k - len(matched)
        report.gaps = len(gaps)
        report.trends = {
            t: sum(1 for tr in trends.values() if tr.trend.value == t)
            for t in ("rising", "flat", "saturated")
        }


def main(argv: list[str] | None = None) -> int:
    del argv  # no options yet; kept for a uniform job interface
    settings = Settings.from_env()
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    try:
        report = Analyst(AnalystStore(engine), load_config()).run()
        print(json.dumps(report.__dict__, default=str))
        return 0
    except Exception as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        return 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
