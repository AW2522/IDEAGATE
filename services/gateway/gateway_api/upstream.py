"""Calls to internal services. Upstream client errors (4xx) pass through unchanged;
an unreachable or failing service becomes 502/503 so the browser never sees internals."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import HTTPException, status

from .settings import get_settings


async def profiles_client() -> AsyncIterator[httpx.AsyncClient]:
    """Dependency: an HTTP client for M2. Tests replace it with an in-process client."""
    settings = get_settings()
    async with httpx.AsyncClient(
        base_url=settings.profiles_url, timeout=settings.upstream_timeout_seconds
    ) as client:
        yield client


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
