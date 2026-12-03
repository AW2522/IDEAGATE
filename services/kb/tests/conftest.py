"""M6 tests run against a real Postgres with pgvector (the vector and full-text queries
cannot run on SQLite). Set KB_TEST_DATABASE_URL to any database on such a server, e.g.

    KB_TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/postgres

A throwaway database is created, migrated with M2's real Alembic history, and dropped
at the end. Without the variable these tests are skipped locally; CI sets
KB_TESTS_REQUIRED=1 so that a missing database fails instead of skipping silently.
The models are replaced by deterministic stand-ins (HashEmbedder, OverlapReranker).
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, insert, text
from sqlalchemy.engine import make_url

from ideagate_common.schemas import Source, SourceItem
from kb_service.inference import HashEmbedder, OverlapReranker
from kb_service.ingest import Ingester
from kb_service.search import Searcher
from kb_service.store import KbStore, raw_items

PROFILES_DIR = Path(__file__).resolve().parents[2] / "profiles"
TABLES = "card_chunks, idea_cards, ingest_runs, raw_items"


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    base = os.environ.get("KB_TEST_DATABASE_URL", "")
    if not base:
        if os.environ.get("KB_TESTS_REQUIRED") == "1":
            pytest.fail("KB_TEST_DATABASE_URL is not set but KB_TESTS_REQUIRED=1")
        pytest.skip("KB_TEST_DATABASE_URL not set (needs Postgres with pgvector)")
    name = f"kb_test_{uuid.uuid4().hex[:10]}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(base).set(database=name).render_as_string(hide_password=False)
    try:
        cfg = Config(str(PROFILES_DIR / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.upgrade(cfg, "head")
        yield url
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def engine(pg_url: str) -> Iterator[Engine]:
    engine = create_engine(pg_url)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
    yield engine
    engine.dispose()


@pytest.fixture
def store(engine: Engine) -> KbStore:
    return KbStore(engine)


@pytest.fixture
def ingester(store: KbStore) -> Ingester:
    return Ingester(store, HashEmbedder())


@pytest.fixture
def searcher(store: KbStore) -> Searcher:
    return Searcher(store, HashEmbedder(), OverlapReranker())


def item(
    source: Source,
    external_id: str,
    title: str,
    summary: str = "",
    *,
    url: str = "",
    tags: list[str] | None = None,
    published: datetime | None = None,
) -> SourceItem:
    return SourceItem(
        source=source,
        external_id=external_id,
        title=title,
        summary=summary,
        url=url or f"https://example.org/{source.value}/{external_id}",
        tags=tags or [],
        published_at=published or datetime(2026, 11, 1, tzinfo=UTC),
        fetched_at=datetime(2026, 12, 3, tzinfo=UTC),
    )


def add_raw(engine: Engine, items: list[SourceItem], seen: datetime | None = None) -> None:
    """Insert or refresh raw items the way M4 does (last_seen_at moves on every sight)."""
    seen = seen or datetime.now(UTC)
    with engine.begin() as conn:
        for i in items:
            updated = conn.execute(
                raw_items.update()
                .where(raw_items.c.source == i.source.value)
                .where(raw_items.c.external_id == i.external_id)
                .values(payload=i.model_dump(mode="json"), last_seen_at=seen)
            ).rowcount
            if not updated:
                conn.execute(
                    insert(raw_items).values(
                        source=i.source.value,
                        external_id=i.external_id,
                        title=i.title,
                        url=i.url,
                        payload=i.model_dump(mode="json"),
                        first_seen_at=seen,
                        last_seen_at=seen,
                        seen_count=1,
                    )
                )
