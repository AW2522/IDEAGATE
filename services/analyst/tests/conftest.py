"""M7 database tests run against a real Postgres with pgvector (`avg(vector)` and the
vector casts cannot run on SQLite). Same switch as the knowledge base tests:
KB_TEST_DATABASE_URL points at any database on such a server; a throwaway database is
created, migrated with M2's Alembic history and dropped. CI sets KB_TESTS_REQUIRED=1.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, insert, text
from sqlalchemy.engine import make_url

from analyst_service.store import AnalystStore
from profile_service.models import Base

PROFILES_DIR = Path(__file__).resolve().parents[2] / "profiles"
TABLES = (
    "niche_gaps, niche_stats, card_niches, niches, analysis_runs, "
    "card_chunks, idea_cards, raw_items"
)


@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    base = os.environ.get("KB_TEST_DATABASE_URL", "")
    if not base:
        if os.environ.get("KB_TESTS_REQUIRED") == "1":
            pytest.fail("KB_TEST_DATABASE_URL is not set but KB_TESTS_REQUIRED=1")
        pytest.skip("KB_TEST_DATABASE_URL not set (needs Postgres with pgvector)")
    name = f"analyst_test_{uuid.uuid4().hex[:10]}"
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
def store(engine: Engine) -> AnalystStore:
    return AnalystStore(engine)


def _vector(values: np.ndarray) -> str:
    return "[" + ",".join(f"{v:.6f}" for v in values) + "]"


TOPICS = {
    "invoices": "invoice billing payments freelancers accounting",
    "tutoring": "students tutoring exams homework flashcards",
    "devops": "kubernetes deploy containers monitoring logs",
}


def seed_cards(
    engine: Engine,
    per_topic: int = 30,
    *,
    seed: int = 0,
    months: tuple[date, ...] = (date(2026, 9, 10), date(2026, 10, 10), date(2026, 11, 10)),
) -> dict[str, list[str]]:
    """Cards in three well separated topics (synthetic 384-dim embeddings around three
    centres, two chunks per card), HN items with points so gaps have a demand signal.
    Returns the card ids per topic."""
    rng = np.random.default_rng(seed)
    centres = rng.normal(size=(len(TOPICS), 384))
    cards_t = Base.metadata.tables["idea_cards"]
    raw_t = Base.metadata.tables["raw_items"]
    now = datetime.now(UTC)
    ids: dict[str, list[str]] = {}
    with engine.begin() as conn:
        for t, (topic, words) in enumerate(TOPICS.items()):
            ids[topic] = []
            for i in range(per_topic):
                card_id = f"card_{topic[:3]}{seed}{i:03d}"
                source = "hn" if i % 2 == 0 else "yc"
                external = f"{topic}-{seed}-{i}"
                published = months[i % len(months)]
                conn.execute(
                    insert(cards_t).values(
                        id=card_id,
                        source=source,
                        external_id=external,
                        name=f"{topic.title()} {i}",
                        summary=words,
                        problem="",
                        customer="",
                        niche_tags=[],
                        stage="unknown",
                        url=f"https://example.com/{external}",
                        url_key=f"example.com/{external}",
                        name_key=f"{topic}{i}",
                        published_at=published,
                        fetched_at=date(2026, 12, 1),
                        text=f"{words} {words}",
                        content_hash="x",
                        created_at=now,
                        updated_at=now,
                    )
                )
                for chunk in range(2):
                    vec = centres[t] + 0.15 * rng.normal(size=384)
                    conn.execute(
                        text(
                            "INSERT INTO card_chunks (card_id, chunk_no, text, embedding) "
                            "VALUES (:c, :n, :t, CAST(:e AS vector))"
                        ),
                        {"c": card_id, "n": chunk, "t": words, "e": _vector(vec)},
                    )
                points = {"invoices": 300, "tutoring": 20, "devops": 5}[topic] + i
                conn.execute(
                    insert(raw_t).values(
                        source=source,
                        external_id=external,
                        title=f"{topic} {i}",
                        url=f"https://example.com/{external}",
                        payload={"metrics": {"points": points, "comments": 1}},
                        first_seen_at=now,
                        last_seen_at=now,
                        seen_count=1,
                    )
                )
                ids[topic].append(card_id)
    return ids
