"""Storage for traces (M13): one JSON-lines file per run, plus a row per run in Postgres.

- The JSON-lines file holds every step in order. It is append-only and easy to read,
  copy or replay later.
- The `traces_index` table holds one summary row per run (owner, workflow, status, cost,
  latency) so runs can be listed and filtered without opening files. The table is
  created by M2's Alembic migration: there is one migration history for the shared
  database (ADR 0001), and M13 only reads and writes its rows.
"""

from __future__ import annotations

import re
import threading
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import (
    Column,
    DateTime,
    Engine,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    insert,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError

from ideagate_common.schemas import TraceRecord

# Run ids become file names, so they must never contain "/" or "..".
RUN_ID_PATTERN = r"^run_[a-f0-9]{12}$"
_RUN_ID = re.compile(RUN_ID_PATTERN)

metadata = MetaData()

# Mirrors the table in services/profiles/migrations/versions/0001_initial_schema.py.
traces_index = Table(
    "traces_index",
    metadata,
    Column("run_id", String(64), primary_key=True),
    Column("user_id", String(64), nullable=True),
    Column("workflow", String(16), nullable=False),
    Column("status", String(16), nullable=False),
    Column("cost_usd", Float, nullable=False, default=0.0),
    Column("latency_ms", Integer, nullable=False, default=0),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


class RunExists(Exception):
    pass


class RunNotFound(Exception):
    pass


def check_run_id(run_id: str) -> str:
    if not _RUN_ID.fullmatch(run_id):
        raise ValueError(f"invalid run id: {run_id!r}")
    return run_id


class TraceStore:
    def __init__(self, engine: Engine, trace_dir: Path) -> None:
        self._engine = engine
        self._dir = trace_dir
        # One process may receive steps of the same run on several threads.
        self._file_lock = threading.Lock()

    def _path(self, run_id: str) -> Path:
        return self._dir / f"{check_run_id(run_id)}.jsonl"

    def check_ready(self) -> None:
        """Raises if the index table cannot be read or the trace folder is not writable."""
        with self._engine.connect() as conn:
            conn.execute(select(traces_index.c.run_id).limit(1))
        self._dir.mkdir(parents=True, exist_ok=True)
        (self._dir / ".ready").write_text("ok", encoding="utf-8")

    # ------------------------------------------------------------------ runs

    def start_run(self, run_id: str, user_id: str | None, workflow: str) -> None:
        check_run_id(run_id)
        try:
            with self._engine.begin() as conn:
                conn.execute(
                    insert(traces_index).values(
                        run_id=run_id,
                        user_id=user_id,
                        workflow=workflow,
                        status="running",
                        cost_usd=0.0,
                        latency_ms=0,
                        created_at=datetime.now(UTC),
                    )
                )
        except IntegrityError as exc:
            raise RunExists(run_id) from exc
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path(run_id).touch()

    def finish_run(self, run_id: str, status: str, latency_ms: int | None) -> None:
        values: dict[str, object] = {"status": status}
        if latency_ms is not None:
            values["latency_ms"] = latency_ms
        with self._engine.begin() as conn:
            result = conn.execute(
                update(traces_index).where(traces_index.c.run_id == run_id).values(**values)
            )
        if result.rowcount == 0:
            raise RunNotFound(run_id)

    def get_run(self, run_id: str) -> dict[str, object]:
        with self._engine.connect() as conn:
            row = (
                conn.execute(select(traces_index).where(traces_index.c.run_id == run_id))
                .mappings()
                .first()
            )
        if row is None:
            raise RunNotFound(run_id)
        return dict(row)

    def list_runs(self, user_id: str, limit: int) -> list[dict[str, object]]:
        query = (
            select(traces_index)
            .where(traces_index.c.user_id == user_id)
            .order_by(traces_index.c.created_at.desc())
            .limit(limit)
        )
        with self._engine.connect() as conn:
            return [dict(r) for r in conn.execute(query).mappings()]

    def recent_runs(self, limit: int) -> list[dict[str, object]]:
        """The newest runs of every user, for the dashboard."""
        query = select(traces_index).order_by(traces_index.c.created_at.desc()).limit(limit)
        with self._engine.connect() as conn:
            return [dict(r) for r in conn.execute(query).mappings()]

    # ----------------------------------------------------------------- steps

    def append_step(self, record: TraceRecord) -> None:
        self.get_run(record.run_id)  # unknown run -> RunNotFound
        line = record.model_dump_json() + "\n"
        with self._file_lock, self._path(record.run_id).open("a", encoding="utf-8") as f:
            f.write(line)
        if record.cost_usd:
            with self._engine.begin() as conn:
                conn.execute(
                    update(traces_index)
                    .where(traces_index.c.run_id == record.run_id)
                    .values(cost_usd=traces_index.c.cost_usd + record.cost_usd)
                )

    def read_steps(self, run_id: str) -> list[TraceRecord]:
        path = self._path(run_id)
        if not path.exists():
            return []
        with path.open(encoding="utf-8") as f:
            steps = [TraceRecord.model_validate_json(line) for line in f if line.strip()]
        return sorted(steps, key=lambda s: s.step_id)
