"""Public API (Guide Section 3). Each route validates input, takes the user id from the
token, and forwards to the internal service that owns the data."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, status
from fastapi.responses import StreamingResponse
from pydantic import Field, model_validator

from ideagate_common.schemas import Dimension, Objection, ProfileFields, Strict

from .auth import CurrentUser
from .ratelimit import api_limit, auth_limit
from .upstream import (
    StreamClientFactory,
    forward,
    orchestrator_client,
    orchestrator_stream_factory,
    profiles_client,
    traces_client,
)

Profiles = Annotated[httpx.AsyncClient, Depends(profiles_client)]
Orchestrator = Annotated[httpx.AsyncClient, Depends(orchestrator_client)]
Traces = Annotated[httpx.AsyncClient, Depends(traces_client)]
StreamFactory = Annotated[StreamClientFactory, Depends(orchestrator_stream_factory)]
IdeaId = Annotated[str, Path(pattern=r"^idea_[a-f0-9]{12}$")]
RunId = Annotated[str, Path(pattern=r"^run_[a-f0-9]{12}$")]

auth_router = APIRouter(prefix="/auth", tags=["auth"], dependencies=[Depends(auth_limit)])
router = APIRouter(dependencies=[Depends(api_limit)])


class Credentials(Strict):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class IdeaCreate(Strict):
    title: str = Field(min_length=3, max_length=200)
    text: str = Field(min_length=10, max_length=5000)


class IdeaRevise(Strict):
    text: str = Field(min_length=10, max_length=5000)


class IdeaDraft(Strict):
    text: str = Field(min_length=10, max_length=5000)


class RunBudget(Strict):
    """A user may lower the run budget; going over it needs an approval."""

    max_steps: int | None = Field(default=None, ge=1, le=10_000)
    max_tokens: int | None = Field(default=None, ge=1, le=10_000_000)
    max_cost_usd: float | None = Field(default=None, ge=0, le=100)
    max_pages: int | None = Field(default=None, ge=0, le=10_000)


class ValidateStart(Strict):
    idea_id: str = Field(pattern=r"^idea_[a-f0-9]{12}$")
    version: int = Field(ge=1, le=1000)
    use_cache: bool = True
    budget: RunBudget | None = None


class DiscoverStart(Strict):
    budget: RunBudget | None = None


class ApprovalDecision(Strict):
    approve: bool


class WhatIf(Strict):
    score_changes: dict[Dimension, float] = Field(default_factory=dict)
    estimated_hours: float | None = Field(default=None, ge=0, le=100_000)
    remove_risk_blockers: bool = False

    @model_validator(mode="after")
    def one_change(self) -> WhatIf:
        if any(not 0 <= v <= 5 for v in self.score_changes.values()):
            raise ValueError("changed scores must be between 0 and 5")
        if not (
            self.score_changes or self.estimated_hours is not None or self.remove_risk_blockers
        ):
            raise ValueError("a what-if needs at least one change")
        return self


class Challenge(Strict):
    objection: Objection


# ----------------------------------------------------------------------------- auth


@auth_router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(body: Credentials, profiles: Profiles) -> Any:
    return await forward(profiles, "POST", "/auth/register", json=body.model_dump())


@auth_router.post("/login")
async def login(body: Credentials, profiles: Profiles) -> Any:
    return await forward(profiles, "POST", "/auth/login", json=body.model_dump())


# -------------------------------------------------------------------------- profile


@router.get("/profile", tags=["profile"])
async def get_profile(user: CurrentUser, profiles: Profiles) -> Any:
    return await forward(profiles, "GET", f"/profiles/{user}")


@router.put("/profile", tags=["profile"])
async def put_profile(body: ProfileFields, user: CurrentUser, profiles: Profiles) -> Any:
    payload = {**body.model_dump(mode="json"), "user_id": user}
    return await forward(profiles, "PUT", f"/profiles/{user}", json=payload)


# ---------------------------------------------------------------------------- ideas


@router.get("/ideas", tags=["ideas"])
async def list_ideas(user: CurrentUser, profiles: Profiles) -> Any:
    return await forward(profiles, "GET", "/ideas", params={"user_id": user})


@router.post("/ideas", tags=["ideas"], status_code=status.HTTP_201_CREATED)
async def create_idea(body: IdeaCreate, user: CurrentUser, profiles: Profiles) -> Any:
    payload = {**body.model_dump(), "user_id": user, "source": "own"}
    return await forward(profiles, "POST", "/ideas", json=payload)


@router.post("/ideas/clarify", tags=["ideas"])
async def clarify_idea(body: IdeaDraft, user: CurrentUser, orch: Orchestrator) -> Any:
    """U5: questions about a new idea, asked only when the answer changes the result."""
    return await forward(orch, "POST", "/clarify", json={"text": body.text, "user_id": user})


@router.get("/ideas/{idea_id}/versions", tags=["ideas"])
async def list_versions(idea_id: IdeaId, user: CurrentUser, profiles: Profiles) -> Any:
    return await forward(profiles, "GET", f"/ideas/{idea_id}/versions", params={"user_id": user})


@router.post("/ideas/{idea_id}/versions", tags=["ideas"], status_code=status.HTTP_201_CREATED)
async def revise_idea(
    idea_id: IdeaId, body: IdeaRevise, user: CurrentUser, profiles: Profiles
) -> Any:
    payload = {"user_id": user, "text": body.text}
    return await forward(profiles, "POST", f"/ideas/{idea_id}/versions", json=payload)


@router.get("/ideas/{idea_id}/versions/{version}/verdict", tags=["ideas"])
async def get_verdict(
    idea_id: IdeaId,
    version: Annotated[int, Path(ge=1, le=1000)],
    user: CurrentUser,
    profiles: Profiles,
) -> Any:
    return await forward(
        profiles,
        "GET",
        f"/ideas/{idea_id}/versions/{version}/verdict",
        params={"user_id": user},
    )


# ----------------------------------------------------------------------------- runs


@router.post("/runs/validate", tags=["runs"], status_code=status.HTTP_202_ACCEPTED)
async def start_validate(body: ValidateStart, user: CurrentUser, orch: Orchestrator) -> Any:
    payload = {**body.model_dump(exclude_none=True), "user_id": user}
    return await forward(orch, "POST", "/runs/validate", json=payload)


@router.post("/runs/discover", tags=["runs"], status_code=status.HTTP_202_ACCEPTED)
async def start_discover(body: DiscoverStart, user: CurrentUser, orch: Orchestrator) -> Any:
    payload = {**body.model_dump(exclude_none=True), "user_id": user}
    return await forward(orch, "POST", "/runs/discover", json=payload)


@router.get("/runs/{run_id}", tags=["runs"])
async def get_run(run_id: RunId, user: CurrentUser, orch: Orchestrator) -> Any:
    return await forward(orch, "GET", f"/runs/{run_id}", params={"user_id": user})


@router.post("/runs/{run_id}/approval", tags=["runs"])
async def decide(
    run_id: RunId, body: ApprovalDecision, user: CurrentUser, orch: Orchestrator
) -> Any:
    payload = {"approve": body.approve, "user_id": user}
    return await forward(orch, "POST", f"/runs/{run_id}/approval", json=payload)


@router.post("/runs/{run_id}/whatif", tags=["runs"], status_code=status.HTTP_202_ACCEPTED)
async def whatif(run_id: RunId, body: WhatIf, user: CurrentUser, orch: Orchestrator) -> Any:
    payload = {**body.model_dump(mode="json", exclude_none=True), "user_id": user}
    return await forward(orch, "POST", f"/runs/{run_id}/whatif", json=payload)


@router.post("/runs/{run_id}/challenge", tags=["runs"], status_code=status.HTTP_202_ACCEPTED)
async def challenge(run_id: RunId, body: Challenge, user: CurrentUser, orch: Orchestrator) -> Any:
    payload = {**body.model_dump(mode="json"), "user_id": user}
    return await forward(orch, "POST", f"/runs/{run_id}/challenge", json=payload)


@router.get("/runs/{run_id}/trace", tags=["runs"])
async def get_trace(run_id: RunId, user: CurrentUser, traces: Traces) -> Any:
    return await forward(traces, "GET", f"/runs/{run_id}/trace", params={"user_id": user})


@router.get("/runs/{run_id}/events", tags=["runs"])
async def run_events(run_id: RunId, user: CurrentUser, make_client: StreamFactory) -> Any:
    """Live progress (Server-Sent Events), passed through from M3 as it arrives."""
    client = make_client()
    request = client.build_request("GET", f"/runs/{run_id}/events", params={"user_id": user})
    try:
        upstream = await client.send(request, stream=True)
    except httpx.TransportError as exc:
        await client.aclose()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "service unavailable") from exc
    if upstream.status_code != 200:
        code = upstream.status_code
        await upstream.aclose()
        await client.aclose()
        raise HTTPException(code if 400 <= code < 500 else status.HTTP_502_BAD_GATEWAY, "rejected")

    async def relay() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    return StreamingResponse(
        relay(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
