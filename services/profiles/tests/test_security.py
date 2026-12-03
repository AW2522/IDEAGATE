from __future__ import annotations

import jwt
import pytest

from profile_service.security import create_token, decode_token, hash_password, verify_password

SECRET = "test-secret-at-least-16-chars"


def test_password_round_trip() -> None:
    stored = hash_password("correct-horse")
    assert stored.startswith("scrypt$")
    assert "correct-horse" not in stored
    assert verify_password("correct-horse", stored)
    assert not verify_password("wrong-horse", stored)


def test_same_password_gets_different_salts() -> None:
    first = hash_password("same-password")
    second = hash_password("same-password")
    assert first != second  # a fresh random salt each time


@pytest.mark.parametrize("stored", ["", "plain", "md5$aa$bb", "scrypt$zz$zz"])
def test_malformed_hash_never_verifies(stored: str) -> None:
    try:
        assert not verify_password("anything", stored)
    except ValueError:
        pytest.fail("malformed hashes must return False, not raise")


def test_token_round_trip() -> None:
    assert decode_token(create_token("u_1", SECRET, 5), SECRET) == "u_1"


def test_expired_token_is_rejected() -> None:
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(create_token("u_1", SECRET, -1), SECRET)


def test_token_signed_with_other_secret_is_rejected() -> None:
    with pytest.raises(jwt.InvalidSignatureError):
        decode_token(create_token("u_1", "another-secret-16-chars!", 5), SECRET)
