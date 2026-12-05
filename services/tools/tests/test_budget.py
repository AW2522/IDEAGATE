"""Run budgets in the tool layer: a run that names itself (X-Run-Id) is held to
config/tools.yaml `run_budget`; cache answers are free; no run id, no run budget.
Every network request counts, the host's robots.txt included (fetched once, then cached)."""

from __future__ import annotations

import httpx

from tool_service.config import RunBudget

from .conftest import Env

PAGE = "https://hn.algolia.com/page"


def page(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text="x" * 100, headers={"content-type": "text/plain"})


def fetch(env: Env, n: int, run: str | None = "run_0123456789ab") -> httpx.Response:
    headers = {"X-Run-Id": run} if run else {}
    return env.client.post("/fetch", json={"url": f"{PAGE}?n={n}"}, headers=headers)


def test_requests_over_the_budget_are_refused(env: Env) -> None:
    env.fetcher.config.run_budget = RunBudget(max_requests=3, max_bytes=10_000)
    env.net.routes[PAGE] = page
    assert fetch(env, 1).status_code == 200  # robots.txt + the page
    assert fetch(env, 2).status_code == 200
    third = fetch(env, 3)
    assert third.status_code == 429
    assert "run budget used" in third.json()["detail"]
    assert int(third.headers["retry-after"]) == 3600  # long: callers do not retry
    assert env.net.calls(PAGE) == 2  # the refused request never left M5
    used = env.client.get("/budget/run_0123456789ab").json()
    assert used["requests"] == 4 and used["bytes"] == 200 and used["max_requests"] == 3


def test_bytes_over_the_budget_stop_the_next_request(env: Env) -> None:
    env.fetcher.config.run_budget = RunBudget(max_requests=50, max_bytes=150)
    env.net.routes[PAGE] = page
    assert fetch(env, 1).status_code == 200
    assert fetch(env, 2).status_code == 200  # 200 bytes now: over the 150 limit
    assert fetch(env, 3).status_code == 429


def test_cache_hits_are_free_and_runs_are_separate(env: Env) -> None:
    env.fetcher.config.run_budget = RunBudget(max_requests=2, max_bytes=10_000)
    env.net.routes[PAGE] = page
    assert fetch(env, 1).status_code == 200
    assert fetch(env, 1).status_code == 200  # same URL: from the cache, not charged
    assert fetch(env, 2, run="run_other").status_code == 200  # another run's budget
    assert fetch(env, 3, run=None).status_code == 200  # no run id: no run budget
    assert fetch(env, 4).status_code == 429


def test_a_bad_run_id_is_rejected(env: Env) -> None:
    r = env.client.post("/fetch", json={"url": PAGE}, headers={"X-Run-Id": "../x"})
    assert r.status_code == 422
