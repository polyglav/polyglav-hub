from __future__ import annotations

import re

from flask import Flask
from flask.testing import FlaskClient


def _form_csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match, "CSRF field missing"
    return match.group(1)


def test_login_screen_and_root_redirect(client: FlaskClient, db) -> None:
    response = client.get("/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
    login = client.get("/login")
    assert login.status_code == 200
    html = login.get_data(as_text=True)
    assert "Sign in" in html
    assert "data-theme-toggle" not in html
    assert 'action="/login"' in html
    assert "polyglav_hub_csrf" in response.headers.get("Set-Cookie", "")
    assert "style=" not in html
    assert _form_csrf(html)


def test_register_login_logout_form_flow(client: FlaskClient, db) -> None:
    page = client.get("/register")
    token = _form_csrf(page.get_data(as_text=True))
    response = client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner User",
            "email": "owner@example.com",
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/home")
    session = client.get("/api/v1/auth/session")
    assert session.status_code == 200
    assert session.get_json()["data"]["user"]["is_admin"] is True
    assert client.get("/login").status_code == 302
    assert client.get("/register").status_code == 302
    logout = client.post("/logout", data={"_csrf": token})
    assert logout.status_code == 302
    assert logout.headers["Location"].endswith("/login")
    assert client.get("/api/v1/auth/session").status_code == 401
    login_page = client.get("/login?next=/apps")
    login_token = _form_csrf(login_page.get_data(as_text=True))
    bad = client.post(
        "/login",
        data={"_csrf": login_token, "email": "owner@example.com", "password": "wrong password", "next": "/apps"},
    )
    assert bad.status_code == 401
    assert "Invalid email or password" in bad.get_data(as_text=True)
    good = client.post(
        "/login",
        data={"_csrf": login_token, "email": "owner@example.com", "password": "a long password", "next": "/apps"},
    )
    assert good.status_code == 302
    assert good.headers["Location"].endswith("/apps")
    assert client.get("/api/v1/auth/session").status_code == 200


def test_register_validation_mismatch_disabled_and_safe_next(client: FlaskClient, db, app: Flask) -> None:
    page = client.get("/register")
    token = _form_csrf(page.get_data(as_text=True))
    mismatch = client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner",
            "email": "owner@example.com",
            "password": "a long password",
            "confirm_password": "different password",
        },
    )
    assert mismatch.status_code == 422
    assert "Passwords do not match" in mismatch.get_data(as_text=True)
    app.config["ALLOW_REGISTRATION"] = False
    disabled = client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner",
            "email": "owner@example.com",
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )
    assert disabled.status_code == 403
    assert "Registration is disabled" in disabled.get_data(as_text=True)
    app.config["ALLOW_REGISTRATION"] = True
    created = client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner",
            "email": "owner@example.com",
            "password": "a long password",
            "confirm_password": "a long password",
            "next": "//evil.example/path",
        },
    )
    assert created.status_code == 302
    assert created.headers["Location"].endswith("/home")
