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
    roles_html = client.get("/settings?tab=roles").get_data(as_text=True)
    assert "Roles" in roles_html and "Create role" in roles_html
    administrator = db.execute("SELECT id FROM hub_roles WHERE key = 'administrator'").fetchone()
    assert f'href="/settings/roles/{administrator["id"]}"' not in roles_html
    token = _csrf_from(roles_html)
    assert client.get("/settings/roles/new").status_code == 200
    users_html = client.get("/settings?tab=users").get_data(as_text=True)
    assert "Users" in users_html and "other@example.com" in users_html
    assert 'href="/settings/users/' in users_html
    assert 'aria-label="Edit user"' in users_html
    assert 'aria-label="Delete user"' in users_html
    assert "Make administrator" not in users_html
    created = client.post(
        "/settings/roles",
        data={"_csrf": token, "key": "installer", "name": "Installer", "permissions": "hub.apps.install"},
        follow_redirects=True,
    )
    assert "Created role Installer." in created.get_data(as_text=True)
    role_row = db.execute("SELECT id FROM hub_roles WHERE key = 'installer'").fetchone()
    assert role_row is not None
    roles_after = client.get("/settings?tab=roles").get_data(as_text=True)
    assert "table-actions" in roles_after
    editor = client.get(f"/settings/roles/{role_row['id']}").get_data(as_text=True)
    assert "Edit role" in editor and "hub.apps.install" in editor
    role = db.execute("SELECT id FROM hub_roles WHERE key = 'installer'").fetchone()
    assert role is not None
    editor = client.get(f"/settings/users/{other['id']}").get_data(as_text=True)
    assert "other@example.com" in editor and "Installer" in editor
    assigned = client.post(
        f"/settings/users/{other['id']}",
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
    enabled = client.post(
        f"/settings/users/{other['id']}/enable", data={"_csrf": token}, follow_redirects=True
    )
    assert "Enabled Other." in enabled.get_data(as_text=True)
    deleted = client.post(
        f"/settings/users/{other['id']}/delete", data={"_csrf": token}, follow_redirects=True
    )
    assert "Deleted Other." in deleted.get_data(as_text=True)
    assert db.execute("SELECT deleted_at FROM users WHERE id = ?", (other["id"],)).fetchone()[0]
    deleted_view = client.get("/settings?tab=users&status=deleted").get_data(as_text=True)
    assert "other@example.com" in deleted_view and 'aria-label="Restore user"' in deleted_view
    restored = client.post(
        f"/settings/users/{other['id']}/restore", data={"_csrf": token}, follow_redirects=True
    )
    assert "Restored Other." in restored.get_data(as_text=True)
    assert db.execute("SELECT deleted_at FROM users WHERE id = ?", (other["id"],)).fetchone()[0] is None
