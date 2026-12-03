"""Alembic environment: reads DATABASE_URL and runs migrations online."""

from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine

from profile_service.models import Base

target_metadata = Base.metadata


def run_migrations() -> None:
    url = context.config.get_main_option("sqlalchemy.url") or os.environ["DATABASE_URL"]
    engine = create_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
