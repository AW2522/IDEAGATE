from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from .conftest import profile_body, register, verdict_body

# ----------------------------------------------------------------------------- auth


class TestAuth:
    def test_register_then_login(self, client: TestClient) -> None:
        user_id = register(client)
        resp = client.post(
            "/auth/login", json={"email": "Student@Uni.edu ", "password": "correct-horse"}
        )
        assert resp.status_code == 200
        assert resp.json()["user_id"] == user_id
        assert resp.json()["token_type"] == "bearer"

    def test_duplicate_email_is_409(self, client: TestClient) -> None:
        register(client)
        resp = client.post(
            "/auth/register", json={"email": "STUDENT@uni.edu", "password": "another-pass"}
        )
        assert resp.status_code == 409

    @pytest.mark.parametrize(
        "body",
        [
            {"email": "not-an-email", "password": "long-enough"},
            {"email": "a@b.co", "password": "short"},
            {"email": "a@b.co"},
        ],
    )
    def test_invalid_input_is_422(self, client: TestClient, body: dict[str, str]) -> None:
        assert client.post("/auth/register", json=body).status_code == 422

    def test_wrong_password_and_unknown_email_look_the_same(self, client: TestClient) -> None:
        register(client)
        wrong = client.post(
            "/auth/login", json={"email": "student@uni.edu", "password": "wrong-horse"}
        )
        unknown = client.post(
            "/auth/login", json={"email": "nobody@uni.edu", "password": "correct-horse"}
        )
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json() == unknown.json()


# -------------------------------------------------------------------------- profile


class TestProfile:
    def test_missing_profile_is_404(self, client: TestClient) -> None:
        user_id = register(client)
        assert client.get(f"/profiles/{user_id}").status_code == 404

    def test_save_and_read(self, client: TestClient) -> None:
        user_id = register(client)
        saved = client.put(f"/profiles/{user_id}", json=profile_body(user_id))
        assert saved.status_code == 200
        assert saved.json()["version"] == 1
        read = client.get(f"/profiles/{user_id}").json()
        assert read["profile"]["skills"] == ["python", "react"]

    def test_version_goes_up_only_when_something_changes(self, client: TestClient) -> None:
        user_id = register(client)
        client.put(f"/profiles/{user_id}", json=profile_body(user_id))
        same = client.put(f"/profiles/{user_id}", json=profile_body(user_id))
        assert same.json()["version"] == 1
        changed = client.put(f"/profiles/{user_id}", json=profile_body(user_id, team_size=1))
        assert changed.json()["version"] == 2

    def test_user_id_mismatch_is_422(self, client: TestClient) -> None:
        user_id = register(client)
        resp = client.put(f"/profiles/{user_id}", json=profile_body("u_someoneelse"))
        assert resp.status_code == 422

    def test_unknown_user_is_404(self, client: TestClient) -> None:
        assert client.put("/profiles/u_ghost", json=profile_body("u_ghost")).status_code == 404

    @pytest.mark.parametrize(
        "bad", [{"hours_per_week": 0}, {"team_size": 0}, {"goal": "fame"}, {"extra": 1}]
    )
    def test_invalid_profile_is_422(self, client: TestClient, bad: dict[str, object]) -> None:
        user_id = register(client)
        resp = client.put(f"/profiles/{user_id}", json=profile_body(user_id, **bad))
        assert resp.status_code == 422


# ---------------------------------------------------------------- ideas and history


def _create_idea(client: TestClient, user_id: str) -> str:
    resp = client.post(
        "/ideas",
        json={
            "user_id": user_id,
            "title": "Study planner",
            "text": "A planner that turns a syllabus into a weekly study plan.",
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["latest_version"] == 1
    idea_id: str = resp.json()["id"]
    return idea_id


class TestIdeas:
    def test_create_list_and_version(self, client: TestClient) -> None:
        user_id = register(client)
        idea_id = _create_idea(client, user_id)
        resp = client.post(
            f"/ideas/{idea_id}/versions",
            json={"user_id": user_id, "text": "Narrowed to first-year engineering students."},
        )
        assert resp.json()["version"] == 2
        ideas = client.get("/ideas", params={"user_id": user_id}).json()
        assert [(i["id"], i["latest_version"]) for i in ideas] == [(idea_id, 2)]

    def test_other_users_cannot_see_an_idea(self, client: TestClient) -> None:
        owner = register(client, "owner@uni.edu")
        intruder = register(client, "intruder@uni.edu")
        idea_id = _create_idea(client, owner)
        resp = client.get(f"/ideas/{idea_id}/versions", params={"user_id": intruder})
        assert resp.status_code == 404
        assert client.get("/ideas", params={"user_id": intruder}).json() == []

    def test_verdict_is_stored_and_shown_in_history(self, client: TestClient) -> None:
        user_id = register(client)
        idea_id = _create_idea(client, user_id)
        assert client.post("/verdicts", json=verdict_body(idea_id)).status_code == 201

        verdict = client.get(f"/ideas/{idea_id}/versions/1/verdict", params={"user_id": user_id})
        assert verdict.status_code == 200
        assert verdict.json()["verdict"] == "GO"
        versions = client.get(f"/ideas/{idea_id}/versions", params={"user_id": user_id}).json()
        assert versions[0]["verdict"] == "GO"
        assert versions[0]["score"] == 74.0

    def test_verdict_for_missing_version_is_404(self, client: TestClient) -> None:
        user_id = register(client)
        idea_id = _create_idea(client, user_id)
        assert client.post("/verdicts", json=verdict_body(idea_id, version=9)).status_code == 404


# ---------------------------------------------------------------------------- cache


def _key(**overrides: object) -> dict[str, object]:
    key: dict[str, object] = {
        "idea_id": "idea_1",
        "version": 1,
        "profile_version": 1,
        "rubrics_version": "r1",
        "weights_version": "w1",
        "engine_version": "m11@v1",
    }
    key.update(overrides)
    return key


class TestCache:
    def test_miss_store_hit(self, client: TestClient) -> None:
        assert client.post("/cache/verdict/lookup", json=_key()).json()["hit"] is False
        stored = client.put(
            "/cache/verdict", json={"key": _key(), "verdict": verdict_body("idea_1")}
        )
        assert stored.status_code == 204
        hit = client.post("/cache/verdict/lookup", json=_key()).json()
        assert hit["hit"] is True
        assert hit["verdict"]["verdict"] == "GO"

    @pytest.mark.parametrize(
        "change",
        [
            {"profile_version": 2},
            {"rubrics_version": "r2"},
            {"weights_version": "w2"},
            {"engine_version": "m11@v2"},
            {"version": 2},
        ],
    )
    def test_any_version_change_misses(self, client: TestClient, change: dict[str, object]) -> None:
        client.put("/cache/verdict", json={"key": _key(), "verdict": verdict_body("idea_1")})
        assert client.post("/cache/verdict/lookup", json=_key(**change)).json()["hit"] is False

    def test_hits_are_visible_in_metrics(self, client: TestClient) -> None:
        client.put("/cache/verdict", json={"key": _key(), "verdict": verdict_body("idea_1")})
        client.post("/cache/verdict/lookup", json=_key())
        assert "ideagate_verdict_cache_hits_total" in client.get("/metrics").text


# --------------------------------------------------------------------------- probes


def test_health_and_ready(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready"}
