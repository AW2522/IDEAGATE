"""The other services M3 talks to: M2 (profiles, ideas, verdicts, cache), M11 (verdict
engine) and M13 (traces). Workflows only see the `Services` interface, so tests can
plug in the real apps in-process instead of starting servers."""

from __future__ import annotations

from typing import Any, Protocol

import httpx

from ideagate_common.schemas import (
    StudentProfile,
    TraceRecord,
    Verdict,
    VerdictRequest,
    WhatIfRequest,
)


class UpstreamError(Exception):
    """Another service refused the request or could not be reached."""

    def __init__(self, service: str, status: int, detail: str) -> None:
        super().__init__(f"{service} answered {status}: {detail}")
        self.service = service
        self.status = status
        self.detail = detail


class Services(Protocol):
    async def get_profile(self, user_id: str) -> tuple[StudentProfile, int]: ...
    async def get_idea_text(self, idea_id: str, version: int, user_id: str) -> str: ...
    async def create_idea(self, user_id: str, title: str, text: str) -> str: ...
    async def engine_versions(self) -> tuple[str, str]: ...
    async def cache_lookup(self, key: dict[str, Any]) -> Verdict | None: ...
    async def cache_store(self, key: dict[str, Any], verdict: Verdict) -> None: ...
    async def save_verdict(self, verdict: Verdict) -> None: ...
    async def verdict(self, request: VerdictRequest) -> Verdict: ...
    async def whatif(self, request: WhatIfRequest) -> Verdict: ...
    async def trace_start(self, run_id: str, user_id: str, workflow: str) -> None: ...
    async def trace_status(self, run_id: str, status: str, latency_ms: int | None) -> None: ...
    async def write(self, record: TraceRecord) -> None: ...  # TraceSink for the Tracer


async def _call(
    client: httpx.AsyncClient,
    service: str,
    method: str,
    path: str,
    *,
    json: Any = None,
    params: dict[str, str] | None = None,
) -> Any:
    try:
        resp = await client.request(method, path, json=json, params=params)
    except httpx.TimeoutException as exc:
        raise UpstreamError(service, 504, "timed out") from exc
    except httpx.TransportError as exc:
        raise UpstreamError(service, 503, "unreachable") from exc
    if resp.status_code >= 400:
        detail = "error"
        if resp.content and resp.headers.get("content-type", "").startswith("application/json"):
            detail = str(resp.json().get("detail", detail))
        raise UpstreamError(service, resp.status_code, detail)
    return resp.json() if resp.content else None


class HttpServices:
    """`Services` over HTTP, one client per service (base URLs from settings)."""

    def __init__(
        self,
        profiles: httpx.AsyncClient,
        verdict: httpx.AsyncClient,
        traces: httpx.AsyncClient,
    ) -> None:
        self.profiles = profiles
        self.verdict_client = verdict
        self.traces = traces

    async def aclose(self) -> None:
        for client in (self.profiles, self.verdict_client, self.traces):
            await client.aclose()

    # ------------------------------------------------------------------- M2

    async def get_profile(self, user_id: str) -> tuple[StudentProfile, int]:
        data = await _call(self.profiles, "M2", "GET", f"/profiles/{user_id}")
        return StudentProfile.model_validate(data["profile"]), int(data["version"])

    async def get_idea_text(self, idea_id: str, version: int, user_id: str) -> str:
        versions = await _call(
            self.profiles, "M2", "GET", f"/ideas/{idea_id}/versions", params={"user_id": user_id}
        )
        for v in versions:
            if v["version"] == version:
                return str(v["text"])
        raise UpstreamError("M2", 404, f"idea {idea_id} has no version {version}")

    async def create_idea(self, user_id: str, title: str, text: str) -> str:
        body = {"user_id": user_id, "title": title, "text": text, "source": "generated"}
        data = await _call(self.profiles, "M2", "POST", "/ideas", json=body)
        return str(data["id"])

    async def cache_lookup(self, key: dict[str, Any]) -> Verdict | None:
        data = await _call(self.profiles, "M2", "POST", "/cache/verdict/lookup", json=key)
        return Verdict.model_validate(data["verdict"]) if data["hit"] else None

    async def cache_store(self, key: dict[str, Any], verdict: Verdict) -> None:
        body = {"key": key, "verdict": verdict.model_dump(mode="json")}
        await _call(self.profiles, "M2", "PUT", "/cache/verdict", json=body)

    async def save_verdict(self, verdict: Verdict) -> None:
        await _call(self.profiles, "M2", "POST", "/verdicts", json=verdict.model_dump(mode="json"))

    # ------------------------------------------------------------------ M11

    async def engine_versions(self) -> tuple[str, str]:
        data = await _call(self.verdict_client, "M11", "GET", "/ready")
        return str(data["engine_version"]), str(data["config_version"])

    async def verdict(self, request: VerdictRequest) -> Verdict:
        body = request.model_dump(mode="json")
        return Verdict.model_validate(
            await _call(self.verdict_client, "M11", "POST", "/verdict", json=body)
        )

    async def whatif(self, request: WhatIfRequest) -> Verdict:
        body = request.model_dump(mode="json")
        return Verdict.model_validate(
            await _call(self.verdict_client, "M11", "POST", "/whatif", json=body)
        )

    # ------------------------------------------------------------------ M13

    async def trace_start(self, run_id: str, user_id: str, workflow: str) -> None:
        body = {"run_id": run_id, "user_id": user_id, "workflow": workflow}
        await _call(self.traces, "M13", "POST", "/runs", json=body)

    async def trace_status(self, run_id: str, status: str, latency_ms: int | None) -> None:
        body: dict[str, Any] = {"status": status}
        if latency_ms is not None:
            body["latency_ms"] = latency_ms
        await _call(self.traces, "M13", "PATCH", f"/runs/{run_id}", json=body)

    async def write(self, record: TraceRecord) -> None:
        body = record.model_dump(mode="json")
        await _call(self.traces, "M13", "POST", f"/runs/{record.run_id}/steps", json=body)
