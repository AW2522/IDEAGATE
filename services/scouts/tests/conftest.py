"""M4 tests: M5 is an httpx.MockTransport answering in M5's /connectors shape, the
database is a SQLite file, snapshots go to a temporary folder. No network is used."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine

from ideagate_common.schemas import Source, SourceItem
from scout_service.main import app, get_scout
from scout_service.scout import Scout
from scout_service.store import RawItemStore, metadata
from scout_service.tools_client import ToolsClient

Answer = Callable[[dict[str, object]], httpx.Response]


def item(source: Source, external_id: str, title: str = "", removed: int = 0) -> SourceItem:
    return SourceItem(
        source=source,
        external_id=external_id,
        title=title or f"{source.value} item {external_id}",
        url=f"https://example.org/{source.value}/{external_id}",
        fetched_at=datetime(2026, 12, 3, tzinfo=UTC),
        injections_removed=removed,
    )


def batch(items: list[SourceItem], status: int = 200) -> httpx.Response:
    """What M5's POST /connectors/{source} answers."""
    body = {
        "source": items[0].source.value if items else "hn",
        "count": len(items),
        "injections_removed": sum(i.injections_removed for i in items),
        "items": [i.model_dump(mode="json") for i in items],
    }
    return httpx.Response(status, json=body)


@dataclass
class FakeTools:
    """Fake M5: `answers[source]` decides the response to each query body."""

    answers: dict[str, Answer] = field(default_factory=dict)
    calls: list[tuple[str, dict[str, object]]] = field(default_factory=list)
    run_ids: list[str | None] = field(default_factory=list)
    sleeps: list[float] = field(default_factory=list)

    def handle(self, request: httpx.Request) -> httpx.Response:
        source = request.url.path.rsplit("/", 1)[-1]
        body = json.loads(request.content)
        self.calls.append((source, body))
        self.run_ids.append(request.headers.get("x-run-id"))
        answer = self.answers.get(source)
        return answer(body) if answer else httpx.Response(502, json={"detail": "no route"})

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

    def client(self) -> ToolsClient:
        http = httpx.AsyncClient(
            base_url="http://tools", transport=httpx.MockTransport(self.handle)
        )
        return ToolsClient(http, sleep=self.sleep)


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'scouts.db'}")
    metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def tools() -> FakeTools:
    return FakeTools()


@pytest.fixture
def scout(tools: FakeTools, engine: Engine, tmp_path: Path) -> Scout:
    return Scout(tools.client(), RawItemStore(engine), tmp_path / "snapshots")


@pytest.fixture
def api(scout: Scout, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'scouts.db'}")
    app.dependency_overrides[get_scout] = lambda: scout
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()
