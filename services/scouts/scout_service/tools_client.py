"""Calls M5 (the tool layer). Scouts never reach the internet themselves: M5 enforces the
allow-list, robots.txt, per-host rate limits and sanitising for them."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

import httpx
from pydantic import BaseModel

from ideagate_common.schemas import Source, SourceItem

from .config import ScoutQuery


class ToolsError(Exception):
    """M5 could not deliver the items (unreachable, refused, or the source failed)."""


class Batch(BaseModel):
    """The part of M5's /connectors answer the scouts use."""

    injections_removed: int
    items: list[SourceItem]


class ToolsClient:
    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        attempts: int = 3,
        max_wait_seconds: float = 70.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.client = client
        self.attempts = attempts
        self.max_wait = max_wait_seconds
        self.sleep = sleep

    async def connector(
        self, source: Source, query: ScoutQuery, run_id: str | None = None
    ) -> Batch:
        """One connector call. A 429 from M5 (the source's rate limit is used up) is
        retried after its Retry-After, if that wait is short; M5 itself already retries
        the source's own errors, so other failures are final. With `run_id`, M5 charges
        the call to that run's budget (its 429 has a long Retry-After: not retried)."""
        headers = {"X-Run-Id": run_id} if run_id else None
        for attempt in range(1, self.attempts + 1):
            try:
                response = await self.client.post(
                    f"/connectors/{source.value}", json=query.model_dump(), headers=headers
                )
            except httpx.HTTPError as exc:
                raise ToolsError(f"M5 unreachable: {type(exc).__name__}") from exc
            if response.status_code == 429 and attempt < self.attempts:
                wait = _seconds(response.headers.get("retry-after"))
                if wait <= self.max_wait:
                    await self.sleep(wait)
                    continue
            if response.status_code != 200:
                raise ToolsError(f"M5 answered {response.status_code}: {_detail(response)}")
            try:
                return Batch.model_validate_json(response.content)
            except ValueError as exc:
                raise ToolsError("M5 answer did not match the SourceItem contract") from exc
        raise ToolsError("M5 kept answering 429")  # pragma: no cover  (loop always returns)


def _seconds(value: str | None) -> float:
    try:
        return max(1.0, float(value or 5))
    except ValueError:
        return 5.0


def _detail(response: httpx.Response) -> str:
    try:
        return str(response.json().get("detail", ""))[:200]
    except ValueError:
        return response.text[:200]
