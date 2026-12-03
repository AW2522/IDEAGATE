"""Calls to internal services. Upstream client errors (4xx) pass through unchanged;
an unreachable or failing service becomes 502/503 so the browser never sees internals."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
from fastapi import HTTPException, status

from .settings import get_settings


def _client(base_url: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=base_url, timeout=get_settings().upstream_timeout_seconds)


async def profiles_client() -> AsyncIterator[httpx.AsyncClient]:
    """Dependency: an HTTP client for M2. Tests replace it with an in-process client."""
    async with _client(get_settings().profiles_url) as client:
        yield client


async def orchestrator_client() -> AsyncIterator[httpx.AsyncClient]:
    """Dependency: an HTTP client for M3."""
    async with _client(get_settings().orchestrator_url) as client:
        yield client


async def traces_client() -> AsyncIterator[httpx.AsyncClient]:
    """Dependency: an HTTP client for M13."""
    async with _client(get_settings().traces_url) as client:
        yield client


StreamClientFactory = Callable[[], httpx.AsyncClient]


def orchestrator_stream_factory() -> StreamClientFactory:
    """Dependency for the SSE proxy. A stream outlives the request handler, so the
    route opens (and closes) its own client instead of using a request-scoped one.
    Reads have no timeout: the stream may wait for a user approval for a long time,
    with M3 sending a keep-alive line every 15 seconds."""

    def make() -> httpx.AsyncClient:
        timeout = httpx.Timeout(get_settings().upstream_timeout_seconds, read=None)
        return httpx.AsyncClient(base_url=get_settings().orchestrator_url, timeout=timeout)

    return make


async def forward(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    *,
    json: Any = None,
    params: dict[str, str] | None = None,
) -> Any:
    try:
        resp = await client.request(method, path, json=json, params=params)
    except httpx.TimeoutException as exc:
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, "service timed out") from exc
    except httpx.TransportError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "service unavailable") from exc

    if resp.status_code >= 500:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "service error")
    if resp.status_code >= 400:
        detail = resp.json().get("detail", "request rejected") if resp.content else "rejected"
        raise HTTPException(resp.status_code, detail)
    return resp.json() if resp.content else None
