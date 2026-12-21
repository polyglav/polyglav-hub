from __future__ import annotations

import re

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.users import create_user


def _csrf_from(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _register(client: FlaskClient, csrf: str, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a long password", "display_name": "Admin"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["user"]


def test_hub_admin_screen_creates_roles_and_assigns_users(
    app: Flask, client: FlaskClient, csrf: str, db
) -> None:
    _register(client, csrf, "admin@example.com")
    with transaction(db):
        other = create_user(db, "other@example.com", "Other", "a long password")
    html = client.get("/settings").get_data(as_text=True)
    assert "Users" in html and "Roles" in html and "other@example.com" in html
    token = _csrf_from(html)
    created = client.post(
        "/settings/roles",
        data={"_csrf": token, "key": "installer", "name": "Installer", "permissions": "hub.apps.install"},
        follow_redirects=True,
    )
    assert "Created role Installer." in created.get_data(as_text=True)
    role = db.execute("SELECT id FROM hub_roles WHERE key = 'installer'").fetchone()
    assert role is not None
    assigned = client.post(
        f"/settings/users/{other['id']}/roles",
        data={"_csrf": token, "roles": ["member", "installer"]},
        follow_redirects=True,
    )
    assert "User roles saved." in assigned.get_data(as_text=True)
    rows = db.execute(
        "SELECT role_id FROM user_hub_roles WHERE user_id = ?", (other["id"],)
    ).fetchall()
    assert len(rows) == 2
    disabled = client.post(
        f"/settings/users/{other['id']}/disable", data={"_csrf": token}, follow_redirects=True
    )
    assert "Disabled Other." in disabled.get_data(as_text=True)
    assert db.execute("SELECT disabled_at FROM users WHERE id = ?", (other["id"],)).fetchone()[0]
