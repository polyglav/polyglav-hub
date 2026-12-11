from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.users import create_user


def _register_admin(client: FlaskClient, csrf: str) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "admin@example.com",
            "password": "a long password",
            "display_name": "Admin",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["user"]


def _login_client(app: Flask, email: str, password: str) -> FlaskClient:
    client = app.test_client()
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    return client


def test_admin_reads_settings_and_deployment(client: FlaskClient, csrf: str, db) -> None:
    _register_admin(client, csrf)
    response = client.get("/api/v1/instance/settings")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["settings"]["PASSWORD_MIN_LENGTH"] == 10
    assert data["settings"]["ALLOW_REGISTRATION"] is True
    deployment = data["deployment"]
    assert deployment["HOST"] == "127.0.0.1"
    assert deployment["SECRET_KEY"] == "set"
    assert "test-secret" not in response.get_data(as_text=True)


def test_admin_updates_settings_and_affects_registration(client: FlaskClient, csrf: str, db, app: Flask) -> None:
    _register_admin(client, csrf)
    response = client.patch(
        "/api/v1/instance/settings",
        json={"PASSWORD_MIN_LENGTH": 14, "BASE_URL": "https://hub.example.com/"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    settings = response.get_json()["data"]["settings"]
    assert settings["PASSWORD_MIN_LENGTH"] == 14
    assert settings["BASE_URL"] == "https://hub.example.com"
    other = app.test_client()
    other_csrf = other.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    short = other.post(
        "/api/v1/auth/register",
        json={"email": "other@example.com", "password": "short enough", "display_name": "Other"},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert short.status_code == 422
    long_enough = other.post(
        "/api/v1/auth/register",
        json={"email": "other@example.com", "password": "a long enough password", "display_name": "Other"},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert long_enough.status_code == 201


def test_settings_validation(client: FlaskClient, csrf: str, db) -> None:
    _register_admin(client, csrf)
    cases = [
        {"UNKNOWN": 1},
        {"ALLOW_REGISTRATION": "yes"},
        {"PASSWORD_MIN_LENGTH": 4},
        {"PASSWORD_MIN_LENGTH": True},
        {"SESSION_LIFETIME_DAYS": 0},
        {"BASE_URL": "ftp://example.com"},
        {"INVITATION_LIFETIME_DAYS": 999},
    ]
    for payload in cases:
        response = client.patch(
            "/api/v1/instance/settings",
            json=payload,
            headers={"X-CSRF-Token": csrf},
        )
        assert response.status_code == 422, payload
    bad_body = client.patch(
        "/api/v1/instance/settings",
        json=["not", "object"],
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_body.status_code == 422


def test_non_admin_cannot_read_or_update_settings(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    _register_admin(client, csrf)
    with transaction(db):
        create_user(db, "member@example.com", "Member", "a long password")
    member = _login_client(app, "member@example.com", "a long password")
    assert member.get("/api/v1/instance/settings").status_code == 403
    member_csrf = member.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    response = member.patch(
        "/api/v1/instance/settings",
        json={"PASSWORD_MIN_LENGTH": 12},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert response.status_code == 403
