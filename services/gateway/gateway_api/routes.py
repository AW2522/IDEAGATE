"""Public API (Guide Section 3). Each route validates input, takes the user id from the
token, and forwards to the internal service that owns the data."""

from __future__ import annotations

from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, Path, status
from pydantic import Field

from ideagate_common.schemas import ProfileFields, Strict

from .auth import CurrentUser
from .ratelimit import api_limit, auth_limit
from .upstream import forward, profiles_client

Profiles = Annotated[httpx.AsyncClient, Depends(profiles_client)]
IdeaId = Annotated[str, Path(pattern=r"^idea_[a-f0-9]{12}$")]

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
