"""Bearer-token authentication. The user id always comes from the verified token."""

from __future__ import annotations

from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .settings import get_settings

_bearer = HTTPBearer(auto_error=False)


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    """Return the logged-in user's id, or answer 401."""
    unauthorized = HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "login required",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized
    try:
        claims = jwt.decode(
            credentials.credentials,
            get_settings().jwt_secret,
            algorithms=["HS256"],
            options={"require": ["exp", "sub"]},
        )
    except jwt.InvalidTokenError as exc:  # expired, tampered, wrong secret, malformed
        raise unauthorized from exc
    return str(claims["sub"])


CurrentUser = Annotated[str, Depends(current_user)]
