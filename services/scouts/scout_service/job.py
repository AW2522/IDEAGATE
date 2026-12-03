"""Scheduled scout run (a Kubernetes CronJob runs this; so can a developer).

    python -m scout_service.job hn            one source
    python -m scout_service.job all           every source in config/scouts.yaml

Prints one JSON report line per source. Exits 1 if any query failed, so the CronJob
shows the failure (and retries it: saving is an upsert, so a retry is harmless).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence

import httpx
from sqlalchemy import create_engine

from ideagate_common.schemas import Source

from .config import load_config
from .scout import Scout
from .settings import Settings
from .store import RawItemStore
from .tools_client import ToolsClient


async def run_job(
    sources: Sequence[Source],
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    config = load_config(settings.config_path)
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    failed = False
    try:
        async with httpx.AsyncClient(
            base_url=settings.tools_url,
            timeout=settings.tools_timeout_seconds,
            transport=transport,
        ) as client:
            scout = Scout(ToolsClient(client), RawItemStore(engine), settings.snapshot_dir)
            for source in sources:
                report, _ = await scout.run(source, config.sources.get(source, []))
                print(json.dumps({"config": config.version, **report.model_dump(mode="json")}))
                failed = failed or not report.ok
    finally:
        engine.dispose()
    return 1 if failed else 0


def parse_sources(argv: Sequence[str] | None) -> list[Source]:
    parser = argparse.ArgumentParser(prog="scout_service.job", description=__doc__)
    parser.add_argument("sources", nargs="+", choices=[*(s.value for s in Source), "all"])
    names = parser.parse_args(argv).sources
    return list(Source) if "all" in names else [Source(n) for n in dict.fromkeys(names)]


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(run_job(parse_sources(argv), Settings.from_env()))


if __name__ == "__main__":
    sys.exit(main())
