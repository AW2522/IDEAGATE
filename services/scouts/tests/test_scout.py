"""A scout run end to end (fake M5, real SQLite, real snapshot files), the M5 client's
retry rules, the CronJob entry point and the HTTP API."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from ideagate_common.schemas import Source
from scout_service.config import ScoutQuery, load_config
from scout_service.job import parse_sources, run_job
from scout_service.scout import Scout
from scout_service.settings import Settings
from scout_service.snapshots import read_snapshot
from scout_service.store import metadata
from scout_service.tools_client import ToolsError

from .conftest import FakeTools, batch, item

Q = ScoutQuery


def test_queries_are_merged_saved_and_snapshotted(scout: Scout, tools: FakeTools) -> None:
    answers = {
        "a": [item(Source.HN, "1"), item(Source.HN, "2", removed=1)],
        "b": [item(Source.HN, "2"), item(Source.HN, "3")],  # "2" again: one item
    }
    tools.answers["hn"] = lambda body: batch(answers[str(body["query"])])
    report, items = asyncio.run(scout.run(Source.HN, [Q(query="a"), Q(query="b", days=7)]))
    assert report.ok
    assert (report.fetched, report.new, report.updated) == (3, 3, 0)
    assert report.injections_removed == 1
    assert {i.external_id for i in items} == {"1", "2", "3"}
    assert report.snapshot and len(read_snapshot(Path(report.snapshot))) == 3
    assert tools.calls[1] == ("hn", {"query": "b", "limit": 50, "days": 7})

    again, _ = asyncio.run(scout.run(Source.HN, [Q(query="a")]))
    assert (again.new, again.updated) == (0, 2)  # re-running is safe: no duplicates


def test_a_failed_query_is_reported_and_the_rest_is_kept(scout: Scout, tools: FakeTools) -> None:
    def answer(body: dict[str, object]) -> httpx.Response:
        if body["query"] == "bad":
            return httpx.Response(502, json={"detail": "github.com answered HTTP 500"})
        return batch([item(Source.GITHUB, "1")])

    tools.answers["github"] = answer
    report, _ = asyncio.run(scout.run(Source.GITHUB, [Q(query="bad"), Q(query="good")]))
    assert not report.ok
    assert report.new == 1
    assert "HTTP 500" in report.errors[0]


def test_nothing_found_writes_no_snapshot(scout: Scout, tools: FakeTools) -> None:
    tools.answers["yc"] = lambda _: batch([])
    report, _ = asyncio.run(scout.run(Source.YC, [Q()]))
    assert report.ok and report.snapshot is None and report.fetched == 0


def test_rate_limited_calls_wait_for_retry_after(scout: Scout, tools: FakeTools) -> None:
    answers = iter([httpx.Response(429, headers={"retry-after": "3"}, json={"detail": "slow"})])
    tools.answers["github"] = lambda _: next(answers, None) or batch([item(Source.GITHUB, "1")])
    report, _ = asyncio.run(scout.run(Source.GITHUB, [Q()]))
    assert report.ok and tools.sleeps == [3.0]


def test_long_rate_limit_waits_fail_instead(scout: Scout, tools: FakeTools) -> None:
    tools.answers["github"] = lambda _: httpx.Response(429, headers={"retry-after": "600"})
    report, _ = asyncio.run(scout.run(Source.GITHUB, [Q()]))
    assert not report.ok and tools.sleeps == []


def test_unreachable_or_malformed_m5_is_a_tools_error(tools: FakeTools) -> None:
    def down(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    client = tools.client()
    client.client = httpx.AsyncClient(base_url="http://tools", transport=httpx.MockTransport(down))
    with pytest.raises(ToolsError, match="unreachable"):
        asyncio.run(client.connector(Source.HN, Q()))

    tools.answers["hn"] = lambda _: httpx.Response(200, json={"items": [{"source": "hn"}]})
    with pytest.raises(ToolsError, match="contract"):
        asyncio.run(tools.client().connector(Source.HN, Q()))


def test_repo_config_is_valid() -> None:
    config = load_config()
    assert set(config.sources) == set(Source)
    assert all(config.sources[s] for s in Source)


# ------------------------------------------------------------------ the job


def _settings(tmp_path: Path) -> Settings:
    url = f"sqlite:///{tmp_path / 'job.db'}"
    from sqlalchemy import create_engine

    engine = create_engine(url)
    metadata.create_all(engine)
    engine.dispose()
    config = tmp_path / "scouts.yaml"
    config.write_text(
        "version: test\nsources:\n  hn: [{query: x}]\n  yc: [{query: ''}]\n", encoding="utf-8"
    )
    return Settings(url, "http://tools", tmp_path / "snaps", config, 5.0)


def test_job_exit_codes_and_report(
    tmp_path: Path, tools: FakeTools, capsys: pytest.CaptureFixture[str]
) -> None:
    settings = _settings(tmp_path)
    transport = httpx.MockTransport(tools.handle)
    tools.answers["hn"] = lambda _: batch([item(Source.HN, "1")])
    tools.answers["yc"] = lambda _: batch([item(Source.YC, "a"), item(Source.YC, "b")])
    assert asyncio.run(run_job([Source.HN, Source.YC], settings, transport=transport)) == 0
    reports = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [(r["source"], r["new"], r["config"]) for r in reports] == [
        ("hn", 1, "test"),
        ("yc", 2, "test"),
    ]

    tools.answers["yc"] = lambda _: httpx.Response(503, json={"detail": "redis"})
    assert asyncio.run(run_job([Source.YC], settings, transport=transport)) == 1
    # github has no queries in this config: reported as a failure, not silently skipped
    assert asyncio.run(run_job([Source.GITHUB], settings, transport=transport)) == 1


def test_job_arguments() -> None:
    assert parse_sources(["all"]) == list(Source)
    assert parse_sources(["yc", "hn", "yc"]) == [Source.YC, Source.HN]
    with pytest.raises(SystemExit):
        parse_sources(["twitter"])


def test_settings_need_a_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        Settings.from_env()


# ------------------------------------------------------------------ the API


def test_on_demand_scout(api: TestClient, tools: FakeTools, scout: Scout) -> None:
    tools.answers["hn"] = lambda _: batch([item(Source.HN, "9", "Study planner")])
    r = api.post("/scout/hn", json={"query": "study", "limit": 5, "days": 30})
    assert r.status_code == 200, r.text
    assert r.json()["items"][0]["title"] == "Study planner"
    assert r.json()["report"]["new"] == 1
    assert tools.calls[-1] == ("hn", {"query": "study", "limit": 5, "days": 30})
    assert api.get("/stats").json()["by_source"] == {"hn": 1}


def test_on_demand_errors(api: TestClient, tools: FakeTools) -> None:
    tools.answers["yc"] = lambda _: httpx.Response(403, json={"detail": "robots.txt"})
    r = api.post("/scout/yc", json={})
    assert r.status_code == 502 and "robots.txt" in r.json()["detail"]
    assert api.post("/scout/hn", json={"limit": 201}).status_code == 422
    assert api.post("/scout/twitter", json={}).status_code == 422


def test_health_and_ready(api: TestClient) -> None:
    assert api.get("/health").json() == {"status": "ok"}
    assert api.get("/ready").json() == {"status": "ready"}
    assert "ideagate_scout_runs_total" in api.get("/metrics").text


def test_config_path_comes_from_the_environment_in_containers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # In the image the repository layout does not exist (a bug found on compose): the
    # mounted file named by SCOUTS_CONFIG must be used without touching repo paths.
    from scout_service.config import config_path

    monkeypatch.setenv("SCOUTS_CONFIG", str(tmp_path / "mounted.yaml"))
    assert config_path() == tmp_path / "mounted.yaml"


def test_the_run_id_goes_on_to_m5_and_a_used_budget_is_final(
    api: TestClient, tools: FakeTools
) -> None:
    tools.answers["hn"] = lambda _: batch([item(Source.HN, "9", "Study planner")])
    headers = {"X-Run-Id": "run_0123456789ab"}
    assert api.post("/scout/hn", json={}, headers=headers).status_code == 200
    assert tools.run_ids[-1] == "run_0123456789ab"

    used = httpx.Response(429, json={"detail": "run budget used"}, headers={"retry-after": "3600"})
    tools.answers["hn"] = lambda _: used
    r = api.post("/scout/hn", json={}, headers=headers)
    assert r.status_code == 502 and "run budget used" in r.json()["detail"]
    assert tools.sleeps == []  # a one-hour Retry-After is not waited for
    assert api.post("/scout/hn", json={}, headers={"X-Run-Id": "a b"}).status_code == 422
