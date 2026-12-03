"""Routes: HTTP only. Parse the request, call a service, map domain errors to status codes.

M2 is internal: the gateway (M1) authenticates the user and passes the user id.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from redis import Redis
from sqlalchemy.orm import Session

from ideagate_common.schemas import StudentProfile, Verdict

from .api_models import (
    CacheKeyIn,
    CacheLookupOut,
    CacheStoreIn,
    Credentials,
    IdeaIn,
    IdeaOut,
    IdeaVersionIn,
    IdeaVersionOut,
    ProfileOut,
    RegisterOut,
    TokenOut,
)
from .cache import VerdictCache, cache_key
from .dependencies import get_redis, get_session
from .services import (
    AuthService,
    Conflict,
    IdeaService,
    InvalidCredentials,
    NotFound,
    ProfileService,
)
from .settings import get_settings

SessionDep = Annotated[Session, Depends(get_session)]
RedisDep = Annotated[Redis, Depends(get_redis)]
UserId = Annotated[str, Query(min_length=1, max_length=32)]

router = APIRouter()


def _not_found(exc: NotFound) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))


# ----------------------------------------------------------------------------- auth


@router.post("/auth/register", status_code=status.HTTP_201_CREATED)
def register(body: Credentials, session: SessionDep) -> RegisterOut:
    try:
        user_id = AuthService(session, get_settings()).register(body.email, body.password)
    except Conflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return RegisterOut(user_id=user_id)


@router.post("/auth/login")
def login(body: Credentials, session: SessionDep) -> TokenOut:
    try:
        return AuthService(session, get_settings()).login(body.email, body.password)
    except InvalidCredentials as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc


# -------------------------------------------------------------------------- profile


@router.get("/profiles/{user_id}")
def get_profile(user_id: str, session: SessionDep) -> ProfileOut:
    try:
        return ProfileService(session).get(user_id)
    except NotFound as exc:
        raise _not_found(exc) from exc


@router.put("/profiles/{user_id}")
def put_profile(user_id: str, body: StudentProfile, session: SessionDep) -> ProfileOut:
    if body.user_id != user_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "user_id does not match")
    try:
        return ProfileService(session).save(body)
    except NotFound as exc:
        raise _not_found(exc) from exc


# ---------------------------------------------------------------------------- ideas


@router.post("/ideas", status_code=status.HTTP_201_CREATED)
def create_idea(body: IdeaIn, session: SessionDep) -> IdeaOut:
    try:
        return IdeaService(session).create(body)
    except NotFound as exc:
        raise _not_found(exc) from exc


@router.get("/ideas")
def list_ideas(user_id: UserId, session: SessionDep) -> list[IdeaOut]:
    return IdeaService(session).list_for_user(user_id)


@router.post("/ideas/{idea_id}/versions", status_code=status.HTTP_201_CREATED)
def add_version(idea_id: str, body: IdeaVersionIn, session: SessionDep) -> IdeaVersionOut:
    try:
        return IdeaService(session).add_version(idea_id, body.user_id, body.text)
    except NotFound as exc:
        raise _not_found(exc) from exc


@router.get("/ideas/{idea_id}/versions")
def list_versions(idea_id: str, user_id: UserId, session: SessionDep) -> list[IdeaVersionOut]:
    try:
        return IdeaService(session).versions(idea_id, user_id)
    except NotFound as exc:
        raise _not_found(exc) from exc


@router.post("/verdicts", status_code=status.HTTP_201_CREATED)
def save_verdict(body: Verdict, session: SessionDep) -> dict[str, str]:
    try:
        return {"verdict_id": IdeaService(session).save_verdict(body)}
    except NotFound as exc:
        raise _not_found(exc) from exc


@router.get("/ideas/{idea_id}/versions/{version}/verdict")
def get_verdict(idea_id: str, version: int, user_id: UserId, session: SessionDep) -> Verdict:
    try:
        return IdeaService(session).verdict(idea_id, version, user_id)
    except NotFound as exc:
        raise _not_found(exc) from exc


# ---------------------------------------------------------------------------- cache


@router.post("/cache/verdict/lookup")
def cache_lookup(body: CacheKeyIn, redis: RedisDep) -> CacheLookupOut:
    verdict = VerdictCache(redis, get_settings().cache_ttl_seconds).get(body)
    return CacheLookupOut(hit=verdict is not None, key=cache_key(body), verdict=verdict)


@router.put("/cache/verdict", status_code=status.HTTP_204_NO_CONTENT)
def cache_store(body: CacheStoreIn, redis: RedisDep) -> Response:
    VerdictCache(redis, get_settings().cache_ttl_seconds).put(body.key, body.verdict)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
