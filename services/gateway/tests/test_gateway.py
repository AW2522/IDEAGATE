from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from gateway_api import ratelimit
from gateway_api.main import app as gateway_app
from gateway_api.upstream import profiles_client

from .conftest import PROFILE, signup

# ------------------------------------------------------------------- auth (U1)


def test_register_login_and_profile_round_trip(client: TestClient) -> None:
    headers = signup(client)
    saved = client.put("/profile", json=PROFILE, headers=headers)
    assert saved.status_code == 200
    assert saved.json()["version"] == 1
    read = client.get("/profile", headers=headers).json()
    assert read["profile"]["skills"] == ["python", "react"]


def test_profile_needs_login(client: TestClient) -> None:
    resp = client.get("/profile")
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "token",
    [
        "not-a-jwt",
        jwt.encode({"sub": "u_1", "exp": datetime.now(UTC) + timedelta(minutes=5)}, "x" * 20),
        jwt.encode(
            {"sub": "u_1", "exp": datetime.now(UTC) - timedelta(minutes=1)},
            "test-secret-at-least-16-chars",
        ),
    ],
    ids=["garbage", "wrong-secret", "expired"],
)
def test_bad_tokens_are_rejected(client: TestClient, token: str) -> None:
    assert client.get("/profile", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_user_id_comes_from_the_token_not_the_body(client: TestClient) -> None:
    """A user cannot write someone else's profile by putting their id in the body."""
    alice = signup(client, "alice@uni.edu")
    resp = client.put("/profile", json={**PROFILE, "user_id": "u_victim"}, headers=alice)
    assert resp.status_code == 422  # unknown field rejected outright


def test_upstream_errors_pass_through(client: TestClient) -> None:
    signup(client)
    dup = client.post("/auth/register", json={"email": "student@uni.edu", "password": "whatever1"})
    assert dup.status_code == 409


# --------------------------------------------------------------------------- ideas


def test_ideas_are_private_to_their_owner(client: TestClient) -> None:
    alice = signup(client, "alice@uni.edu")
    bob = signup(client, "bob@uni.edu")
    idea = client.post(
        "/ideas",
        json={"title": "Study planner", "text": "Turns a syllabus into a weekly plan."},
        headers=alice,
    ).json()
    assert client.get("/ideas", headers=alice).json()[0]["id"] == idea["id"]
    assert client.get("/ideas", headers=bob).json() == []
    assert client.get(f"/ideas/{idea['id']}/versions", headers=bob).status_code == 404


def test_revise_idea_creates_version_2(client: TestClient) -> None:
    headers = signup(client)
    idea = client.post(
        "/ideas",
        json={"title": "Study planner", "text": "Turns a syllabus into a weekly plan."},
        headers=headers,
    ).json()
    resp = client.post(
        f"/ideas/{idea['id']}/versions",
        json={"text": "Narrowed to first-year engineering students."},
        headers=headers,
    )
    assert resp.status_code == 201
    assert resp.json()["version"] == 2


# ------------------------------------------------------------------ input validation


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/ideas", {"title": "x", "text": "too short"}),
        ("post", "/ideas", {"title": "Valid title", "text": "y" * 5001}),
        ("put", "/profile", {**PROFILE, "hours_per_week": -1}),
        ("put", "/profile", {**PROFILE, "goal": "fame"}),
    ],
)
def test_invalid_input_is_422(
    client: TestClient, method: str, path: str, body: dict[str, object]
) -> None:
    headers = signup(client)
    assert getattr(client, method)(path, json=body, headers=headers).status_code == 422


def test_malformed_idea_id_is_rejected_before_forwarding(client: TestClient) -> None:
    headers = signup(client)
    assert client.get("/ideas/../admin/versions", headers=headers).status_code in (404, 422)
    assert client.get("/ideas/not-an-id/versions", headers=headers).status_code == 422


# ------------------------------------------------------------------------ rate limits


@pytest.fixture
def mid_window(monkeypatch: pytest.MonkeyPatch) -> None:
    """Hold the limiter's clock in the middle of a one-minute window: a test that crossed a
    minute boundary between its requests would start a new count and fail at random."""
    now = (int(time.time()) // 60) * 60 + 30.0
    monkeypatch.setattr(ratelimit, "time", SimpleNamespace(time=lambda: now))


@pytest.mark.usefixtures("mid_window")
def test_login_is_rate_limited(client: TestClient) -> None:
    creds = {"email": "someone@uni.edu", "password": "wrong-password"}
    codes = [client.post("/auth/login", json=creds).status_code for _ in range(6)]
    assert codes[:5] == [401] * 5  # limit is 5 per minute in the tests
    assert codes[5] == 429


@pytest.mark.usefixtures("mid_window")
def test_rate_limit_response_says_when_to_retry(client: TestClient) -> None:
    creds = {"email": "someone@uni.edu", "password": "wrong-password"}
    for _ in range(5):
        client.post("/auth/login", json=creds)
    resp = client.post("/auth/login", json=creds)
    assert 1 <= int(resp.headers["retry-after"]) <= 60


# --------------------------------------------------------------- upstream failures


def test_unreachable_service_is_503(client: TestClient) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async def broken():  # type: ignore[no-untyped-def]
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(refuse), base_url="http://m2"
        ) as c:
            yield c

    gateway_app.dependency_overrides[profiles_client] = broken
    assert client.post("/auth/login", json={"email": "a@b.co", "password": "whatever1"}).json() == {
        "detail": "service unavailable"
    }
    assert client.get("/ready").status_code == 503


def test_upstream_500_becomes_502_without_details(client: TestClient) -> None:
    async def failing():  # type: ignore[no-untyped-def]
        transport = httpx.MockTransport(lambda r: httpx.Response(500, text="Traceback ..."))
        async with httpx.AsyncClient(transport=transport, base_url="http://m2") as c:
            yield c

    gateway_app.dependency_overrides[profiles_client] = failing
    resp = client.post("/auth/login", json={"email": "a@b.co", "password": "whatever1"})
    assert resp.status_code == 502
    assert "Traceback" not in resp.text


# ---------------------------------------------------------------------------- probes


def test_health_ready_and_metrics(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
    client.get("/profile")
    assert 'route="/profile",status="401"' in client.get("/metrics").text
