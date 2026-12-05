"""One scout run: ask M5 for every query of a source, merge the answers, save them to
`raw_items` (upsert) and to a snapshot file. Used by the CronJob (job.py) and by M3
on demand (main.py), so both behave the same way."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from pathlib import Path

from prometheus_client import Counter
from pydantic import Field

from ideagate_common.schemas import Source, SourceItem, Strict

from .config import ScoutQuery
from .snapshots import write_snapshot
from .store import RawItemStore
from .tools_client import ToolsClient, ToolsError

ITEMS = Counter("ideagate_scout_items_total", "Items saved by scouts", ["source", "outcome"])
RUNS = Counter("ideagate_scout_runs_total", "Scout runs", ["source", "result"])


class ScoutReport(Strict):
    source: Source
    queries: int
    fetched: int = Field(description="unique items returned by M5")
    new: int
    updated: int
    injections_removed: int
    snapshot: str | None
    errors: list[str]

    @property
    def ok(self) -> bool:
        return not self.errors


class Scout:
    def __init__(self, tools: ToolsClient, store: RawItemStore, snapshot_dir: Path) -> None:
        self.tools = tools
        self.store = store
        self.snapshot_dir = snapshot_dir

    async def run(
        self, source: Source, queries: Sequence[ScoutQuery], run_id: str | None = None
    ) -> tuple[ScoutReport, list[SourceItem]]:
        """Queries run one after another (they share the source's rate limit anyway).
        A failed query is reported and the others still count: partial data is saved."""
        found: dict[str, SourceItem] = {}
        errors: list[str] = []
        removed = 0
        if not queries:
            errors.append("no queries configured for this source")
        for query in queries:
            try:
                batch = await self.tools.connector(source, query, run_id)
            except ToolsError as exc:
                errors.append(f"query {query.query or '(default listing)'!r}: {exc}")
                continue
            removed += batch.injections_removed
            for item in batch.items:
                found[item.external_id] = item
        items = list(found.values())
        snapshot = None
        new = updated = 0
        if items:
            saved = await asyncio.to_thread(self.store.save, items)
            new, updated = saved.new, saved.updated
            path = await asyncio.to_thread(write_snapshot, self.snapshot_dir, source, items)
            snapshot = str(path)
        ITEMS.labels(source.value, "new").inc(new)
        ITEMS.labels(source.value, "updated").inc(updated)
        RUNS.labels(source.value, "ok" if not errors else "partial" if items else "failed").inc()
        report = ScoutReport(
            source=source,
            queries=len(queries),
            fetched=len(items),
            new=new,
            updated=updated,
            injections_removed=removed,
            snapshot=snapshot,
            errors=errors,
        )
        return report, items
