"""Request and response bodies of the M2 HTTP API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from ideagate_common.schemas import Strict, StudentProfile, Verdict

_EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class Credentials(Strict):
    email: str = Field(pattern=_EMAIL, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalise_email(cls, email: object) -> object:
        # Runs before the format check, so " Student@Uni.edu " is accepted as one account.
        return email.strip().lower() if isinstance(email, str) else email


class RegisterOut(Strict):
    user_id: str


class TokenOut(Strict):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user_id: str


class ProfileOut(Strict):
    profile: StudentProfile
    version: int
    updated_at: datetime


class IdeaIn(Strict):
    user_id: str
    title: str = Field(min_length=3, max_length=200)
    text: str = Field(min_length=10, max_length=5000)
    source: Literal["own", "generated"] = "own"


class IdeaVersionIn(Strict):
    user_id: str
    text: str = Field(min_length=10, max_length=5000)


class IdeaOut(Strict):
    id: str
    user_id: str
    title: str
    source: str
    latest_version: int
    created_at: datetime


class IdeaVersionOut(Strict):
    idea_id: str
    version: int
    text: str
    created_at: datetime
    verdict: str | None = None
    score: float | None = None


class CacheKeyIn(Strict):
    """Everything that can change a verdict must be part of the cache key."""

    idea_id: str
    version: int = Field(ge=1)
    profile_version: int = Field(ge=1)
    rubrics_version: str
    weights_version: str
    engine_version: str


class CacheLookupOut(Strict):
    hit: bool
    key: str
    verdict: Verdict | None = None


class CacheStoreIn(Strict):
    key: CacheKeyIn
    verdict: Verdict
