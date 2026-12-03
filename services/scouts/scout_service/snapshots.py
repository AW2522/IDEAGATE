"""Snapshot files: every scout run is also kept as one gzip-compressed JSON-lines file,
SNAPSHOT_DIR/<source>/<UTC time>.jsonl.gz. Unlike the table (latest state only), the
snapshots show exactly what a source returned at that time, so ingestion and later
evaluation can be re-run on the same input (replay)."""

from __future__ import annotations

import gzip
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from ideagate_common.schemas import Source, SourceItem

SUFFIX = ".jsonl.gz"


def write_snapshot(
    directory: Path,
    source: Source,
    items: Sequence[SourceItem],
    *,
    keep: int = 60,
    now: datetime | None = None,
) -> Path:
    """Write atomically (a temporary file, then rename), then keep only the newest `keep`."""
    folder = directory / source.value
    folder.mkdir(parents=True, exist_ok=True)
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%S%fZ")
    path = folder / f"{stamp}{SUFFIX}"
    partial = folder / f".{stamp}.partial"
    with gzip.open(partial, "wt", encoding="utf-8") as out:
        for item in items:
            out.write(item.model_dump_json() + "\n")
    partial.replace(path)
    for old in sorted(folder.glob(f"*{SUFFIX}"))[:-keep]:
        old.unlink()
    return path


def read_snapshot(path: Path) -> list[SourceItem]:
    with gzip.open(path, "rt", encoding="utf-8") as lines:
        return [SourceItem.model_validate_json(line) for line in lines if line.strip()]
