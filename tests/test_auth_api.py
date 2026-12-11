from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.domain.users import normalize_email


def register(
    client: FlaskClient,
    csrf: str,
    email: str,
    password: str = "a long password",
    display_name: str = "User",
):
    return client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": display_name,
        },
        headers={"X-CSRF-Token": csrf},
    )


def login(client: FlaskClient, csrf: str, email: str, password: str = "a long password"):
    return client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"X-CSRF-Token": csrf},
    )


def test_register_first_user_is_admin_and_session_works(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    response = register(client, csrf, "Owner@Example.com", display_name="Owner")
    assert response.status_code == 201
    payload = response.get_json()
    assert payload["data"]["user"]["email"] == "owner@example.com"
    assert payload["data"]["user"]["is_admin"] is True
    cookie = response.headers["Set-Cookie"]
    assert app.config["AUTH_COOKIE_NAME"] in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie
    session = client.get("/api/v1/auth/session")
    assert session.status_code == 200
    assert session.get_json()["data"]["user"]["email"] == "owner@example.com"
    assert session.get_json()["data"]["auth_method"] == "cookie"
    assert "password_hash" not in session.get_json()["data"]["user"]


def test_register_second_user_is_not_admin(client: FlaskClient, csrf: str, db) -> None:
    assert register(client, csrf, "owner@example.com").status_code == 201
    response = register(client, csrf, "member@example.com")
    assert response.status_code == 201
    assert response.get_json()["data"]["user"]["is_admin"] is False


def test_register_duplicate_and_disabled(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    assert register(client, csrf, "owner@example.com").status_code == 201
    duplicate = register(client, csrf, "OWNER@example.com")
    assert duplicate.status_code == 409
    app.config["ALLOW_REGISTRATION"] = False
    disabled = register(client, csrf, "other@example.com")
    assert disabled.status_code == 403
    assert disabled.get_json()["error"]["code"] == "forbidden"


def test_register_password_minimum(client: FlaskClient, csrf: str, db) -> None:
    response = register(client, csrf, "owner@example.com", password="short")
    assert response.status_code == 422
    assert "Set-Cookie" not in response.headers


def test_login_and_logout(client: FlaskClient, csrf: str, db) -> None:
    assert register(client, csrf, "owner@example.com").status_code == 201
    first = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert first.status_code == 200
    assert client.get("/api/v1/auth/session").status_code == 401
    bad = login(client, csrf, "owner@example.com", "wrong password")
    assert bad.status_code == 401
    assert bad.get_json()["error"]["code"] == "unauthorized"
    good = login(client, csrf, " OWNER@example.com ")
    assert good.status_code == 200
    assert good.get_json()["data"]["user"]["email"] == normalize_email("owner@example.com")
    assert client.get("/api/v1/auth/session").status_code == 200


def test_login_rate_limit(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    assert register(client, csrf, "owner@example.com").status_code == 201
    app.config["LOGIN_RATE_LIMIT"] = 2
    app.config["LOGIN_RATE_WINDOW"] = 300
    assert login(client, csrf, "owner@example.com", "wrong").status_code == 401
    assert login(client, csrf, "owner@example.com", "wrong").status_code == 401
    limited = login(client, csrf, "owner@example.com", "wrong")
    assert limited.status_code == 429
    assert limited.get_json()["error"]["code"] == "rate_limited"
    assert limited.get_json()["error"]["details"]["retry_after"] >= 1


def test_logout_requires_authentication(client: FlaskClient, csrf: str, db) -> None:
    response = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf})
    assert response.status_code == 401
