"""FastAPI dependencies: one database session per request, shared Redis client.
Tests override get_session and get_redis to use SQLite and an in-memory Redis."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from redis import Redis
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from .settings import get_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    url = get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL must be set")
    return create_engine(url, pool_pre_ping=True)


def get_session() -> Iterator[Session]:
    factory = sessionmaker(bind=get_engine(), expire_on_commit=False)
    with factory() as session:
        yield session


@lru_cache(maxsize=1)
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url, socket_timeout=2)
