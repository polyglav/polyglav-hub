from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.users import create_user


def _register(client: FlaskClient, csrf: str, email: str = "owner@example.com"):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "a long password",
            "display_name": "Owner",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response


def test_profile_update(client: FlaskClient, csrf: str, db) -> None:
    _register(client, csrf)
    response = client.get("/api/v1/me")
    assert response.status_code == 200
    assert response.get_json()["data"]["user"]["email"] == "owner@example.com"
    updated = client.patch(
        "/api/v1/me",
        json={"display_name": "New Name", "email": "NEW@example.com"},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200
    user = updated.get_json()["data"]["user"]
    assert user["display_name"] == "New Name"
    assert user["email"] == "new@example.com"
    assert client.get("/api/v1/auth/session").get_json()["data"]["user"]["display_name"] == "New Name"


def test_profile_update_duplicate_email_conflicts(client: FlaskClient, csrf: str, db) -> None:
    _register(client, csrf)
    with transaction(db):
        create_user(db, "other@example.com", "Other", "a long password")
    response = client.patch(
        "/api/v1/me",
        json={"email": "other@example.com"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "conflict"


def test_profile_requires_authentication(client: FlaskClient, csrf: str, db) -> None:
    assert client.get("/api/v1/me").status_code == 401
    assert (
        client.patch(
            "/api/v1/me",
            json={"display_name": "Anon"},
            headers={"X-CSRF-Token": csrf},
        ).status_code
        == 401
    )


def test_password_change_revokes_other_sessions(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    _register(client, csrf)
    other = app.test_client()
    other_csrf = other.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    login = other.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert login.status_code == 200
    assert other.get("/api/v1/auth/session").status_code == 200
    wrong = client.post(
        "/api/v1/me/password",
        json={"current_password": "wrong", "new_password": "a newer long password"},
        headers={"X-CSRF-Token": csrf},
    )
    assert wrong.status_code == 422
    assert wrong.get_json()["error"]["details"]["field"] == "current_password"
    changed = client.post(
        "/api/v1/me/password",
        json={"current_password": "a long password", "new_password": "a newer long password"},
        headers={"X-CSRF-Token": csrf},
    )
    assert changed.status_code == 200
    assert client.get("/api/v1/auth/session").status_code == 200
    assert other.get("/api/v1/auth/session").status_code == 401
    old_login = other.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert old_login.status_code == 401
    new_login = other.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "a newer long password"},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert new_login.status_code == 200
