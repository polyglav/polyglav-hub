from __future__ import annotations

import pytest

from polyglav_hub.db import transaction
from polyglav_hub.domain.users import (
    authenticate,
    create_user,
    get_user,
    hash_password,
    normalize_email,
    validate_email,
    validate_password,
    verify_password,
)
from polyglav_hub.errors import ApiError


def test_create_and_authenticate_user(db) -> None:
    user = create_user(
        db,
        "  Owner@Example.com ",
        "Owner User",
        "a long password",
        is_admin=True,
    )
    assert user["email"] == "owner@example.com"
    assert user["display_name"] == "Owner User"
    assert user["is_admin"] is True
    assert "password_hash" not in user
    row = get_user(db, user["id"])
    assert row is not None
    assert row["password_hash"] != "a long password"
    assert authenticate(db, "OWNER@example.com", "a long password") == user
    assert authenticate(db, "owner@example.com", "wrong password") is None
    assert authenticate(db, "missing@example.com", "a long password") is None


def test_duplicate_email_conflicts(db) -> None:
    create_user(db, "owner@example.com", "Owner", "a long password")
    with pytest.raises(ApiError) as error:
        create_user(db, "OWNER@example.com", "Other", "a long password")
    assert error.value.code == "conflict"
    assert error.value.status == 409


def test_email_validation() -> None:
    assert normalize_email(" A@B.COM ") == "a@b.com"
    assert validate_email("a@b.com") == "a@b.com"
    for email in ("", "missing", "a@b", "a b@c.com"):
        with pytest.raises(ApiError) as error:
            validate_email(email)
        assert error.value.status == 422


def test_password_validation() -> None:
    assert validate_password("a long password", 10) == "a long password"
    with pytest.raises(ApiError) as error:
        validate_password("short", 10)
    assert error.value.status == 422
    with pytest.raises(ApiError):
        validate_password(None, 10)


def test_password_hashing() -> None:
    encoded = hash_password("a long password")
    assert encoded != "a long password"
    assert verify_password(encoded, "a long password")
    assert not verify_password(encoded, "wrong password")


def test_create_user_requires_transactionless_commit(db) -> None:
    with transaction(db):
        user = create_user(db, "tx@example.com", "Tx", "a long password")
    assert get_user(db, user["id"]) is not None
