"""Ingestion (M6i): raw items -> idea cards -> chunks -> embeddings, in the database.

    python -m kb_service.ingest            items seen since the last successful run
    python -m kb_service.ingest --full     every raw item (after changing the card rules)

Safe to repeat: a card's id comes from its source item, so a re-run updates cards
instead of adding new ones, and a card whose content hash is unchanged is not embedded
again. Prints one JSON report, then the drift report (kb_service.drift) on a second line;
exits 1 if the run failed (the CronJob then shows it). Drift alerts do not fail the run.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from prometheus_client import Counter
from sqlalchemy import create_engine

from .cards import CardDraft, build
from .drift import drift_report
from .inference import Embedder, OnnxEmbedder
from .settings import Settings
from .store import KbStore

CARDS = Counter("ideagate_kb_ingested_cards_total", "Cards written by ingestion", ["outcome"])

# Two cards with the same product name are the same product only if their texts are
# also this similar (cosine of the first chunks): names alone collide ("Atlas", "Pulse").
DUPLICATE_SIMILARITY = 0.80


@dataclass
class Report:
    run_id: int = 0
    full: bool = False
    since: str | None = None
    counts: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(
            (
                "raw_seen",
                "cards_new",
                "cards_updated",
                "cards_unchanged",
                "duplicates",
                "chunks_embedded",
            ),
            0,
        )
    )
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


class Ingester:
    def __init__(self, store: KbStore, embedder: Embedder) -> None:
        self.store = store
        self.embedder = embedder

    def run(self, *, full: bool = False) -> Report:
        since = None if full else self.store.last_successful_start()
        report = Report(full=full, since=since.isoformat() if since else None)
        report.run_id = self.store.start_run(full=full)
        try:
            for batch in self.store.raw_batches(since):
                self._batch([build(item, model=self.embedder.name) for item in batch], report)
        except Exception as exc:  # recorded on the run, then reported by the exit code
            report.error = f"{type(exc).__name__}: {exc}"[:2000]
        self.store.finish_run(report.run_id, report.counts, report.error)
        return report

    def _batch(self, drafts: Sequence[CardDraft], report: Report) -> None:
        counts = report.counts
        counts["raw_seen"] += len(drafts)
        known = self.store.hashes([d.card.id for d in drafts])
        changed = [d for d in drafts if known.get(d.card.id) != d.content_hash]
        unchanged = [d.card.id for d in drafts if known.get(d.card.id) == d.content_hash]
        counts["cards_unchanged"] += len(unchanged)
        self.store.touch(unchanged, datetime.now(UTC).date())
        if not changed:
            return
        texts = [t for d in changed for t in d.chunks]
        vectors = self.embedder.embed_passages(texts)
        counts["chunks_embedded"] += len(texts)
        position = 0
        with self.store.engine.begin() as conn:
            for draft in changed:
                own = vectors[position : position + len(draft.chunks)]
                position += len(draft.chunks)
                original = (
                    self.store.find_duplicate(conn, draft, own[0], DUPLICATE_SIMILARITY)
                    if own
                    else None
                )
                self.store.save(conn, draft, own, original)
                outcome = "updated" if draft.card.id in known else "new"
                counts[f"cards_{outcome}"] += 1
                CARDS.labels(outcome).inc()
                if original:
                    counts["duplicates"] += 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="kb_service.ingest", description=__doc__)
    parser.add_argument("--full", action="store_true", help="re-read every raw item")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    try:
        embedder = OnnxEmbedder(settings.models_dir, threads=settings.threads)
        store = KbStore(engine)
        report = Ingester(store, embedder).run(full=args.full)
        print(
            json.dumps(
                {
                    "run_id": report.run_id,
                    "full": report.full,
                    "since": report.since,
                    **report.counts,
                    "error": report.error,
                }
            ),
            flush=True,
        )
        if report.ok:
            print(json.dumps({"drift_report": drift_report(store)}))
    finally:
        engine.dispose()
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
