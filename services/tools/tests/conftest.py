"""M5 tests: the internet is an httpx.MockTransport, Redis is fakeredis, sleeps are recorded
instead of slept, and the clock is set by the test. Nothing leaves this machine."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import fakeredis
import httpx
import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("SCOUT_USER_AGENT", "IdeaGate-test/0.1")

from tool_service.config import load_config  # noqa: E402
from tool_service.fetcher import Fetcher  # noqa: E402
from tool_service.main import app, get_fetcher  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
REPO = Path(__file__).resolve().parents[3]

Handler = Callable[[httpx.Request], httpx.Response]


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@dataclass
class Net:
    """A fake internet: routes by URL prefix, records every request and every sleep."""

    routes: dict[str, Handler] = field(default_factory=dict)
    requests: list[httpx.Request] = field(default_factory=list)
    sleeps: list[float] = field(default_factory=list)
    now: float = 1_000_000_030.0  # 30 s into a minute (minutes start at multiples of 60)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        for prefix, handler in self.routes.items():
            if url.startswith(prefix):
                return handler(request)
        if url.endswith("/robots.txt"):
            return httpx.Response(404)
        return httpx.Response(404, text="not routed in the test")

    def calls(self, prefix: str) -> int:
        return sum(1 for r in self.requests if str(r.url).startswith(prefix))

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@dataclass
class Env:
    client: TestClient
    net: Net
    fetcher: Fetcher


@pytest.fixture
def env() -> Iterator[Env]:
    net = Net()
    server = fakeredis.FakeServer()
    redis = fakeredis.FakeAsyncRedis(server=server)
    fetcher = Fetcher(
        load_config(REPO / "config" / "tools.yaml"),
        redis,
        httpx.AsyncClient(transport=httpx.MockTransport(net.handle)),
        "IdeaGate-test/0.1",
        sleep=net.sleep,
        clock=lambda: net.now,
    )
    fetcher.redis_server = server  # type: ignore[attr-defined]  # lets a test take Redis down
    app.dependency_overrides[get_fetcher] = lambda: fetcher
    with TestClient(app) as client:
        yield Env(client, net, fetcher)
    app.dependency_overrides.clear()
