from __future__ import annotations

import re

from flask import Flask
from flask.testing import FlaskClient


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _register(client: FlaskClient, email: str = "owner@example.com") -> None:
    token = _csrf(client.get("/register").get_data(as_text=True))
    client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner",
            "email": email,
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )


def test_profile_update_and_password_change(client: FlaskClient, db) -> None:
    assert client.get("/profile").status_code == 302
    _register(client)
    page = client.get("/profile")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Account details" in html
    assert "owner@example.com" in html
    token = _csrf(html)
    updated = client.post(
        "/profile",
        data={
            "_csrf": token,
            "display_name": "New Name",
            "email": "NEW@example.com",
        },
    )
    assert updated.status_code == 302
    me = client.get("/api/v1/me").get_json()["data"]["user"]
    assert me["display_name"] == "New Name"
    assert me["email"] == "new@example.com"
    page = client.get("/profile").get_data(as_text=True)
    token = _csrf(page)
    mismatch = client.post(
        "/profile/password",
        data={
            "_csrf": token,
            "current_password": "a long password",
            "new_password": "another long password",
            "confirm_password": "different password",
        },
    )
    assert mismatch.status_code == 302
    assert client.get("/api/v1/me").status_code == 200
    wrong = client.post(
        "/profile/password",
        data={
            "_csrf": token,
            "current_password": "wrong password",
            "new_password": "another long password",
            "confirm_password": "another long password",
        },
    )
    assert wrong.status_code == 302
    changed = client.post(
        "/profile/password",
        data={
            "_csrf": token,
            "current_password": "a long password",
            "new_password": "another long password",
            "confirm_password": "another long password",
        },
    )
    assert changed.status_code == 302
    # Existing session remains valid and new password authenticates through the API.
    assert client.get("/api/v1/me").status_code == 200
    api = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    client.post("/logout", data={"_csrf": token})
    fresh = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    assert client.post(
        "/api/v1/auth/login",
        json={"email": "new@example.com", "password": "another long password"},
        headers={"X-CSRF-Token": fresh},
    ).status_code == 200
    remaining = client.get("/profile").get_data(as_text=True)
    assert "new@example.com" in remaining
    assert api
