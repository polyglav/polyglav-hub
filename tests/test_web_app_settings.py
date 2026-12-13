from __future__ import annotations

import re
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _setup(app: Flask, client: FlaskClient, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    sync_catalog(db, [str(FIXTURE_PACKAGES)], kernel_version="0.4.0")
    token = _csrf(client.get("/register").get_data(as_text=True))
    client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner",
            "email": "owner@example.com",
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )
    token = _csrf(client.get("/apps/catalog").get_data(as_text=True))
    installed = client.post("/apps/catalog/sample-app/install", data={"_csrf": token})
    assert installed.status_code == 302
    return db.execute("SELECT id FROM apps WHERE definition_key = 'sample-app'").fetchone()["id"]


def test_general_settings_declared_settings_disable_enable(
    app: Flask, client: FlaskClient, db, monkeypatch
) -> None:
    app_id = _setup(app, client, db, monkeypatch)
    response = client.get("/a/sample-app/settings")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "General" in html and "Access" in html and "Packages" in html
    assert 'name="description"' in html
    assert 'name="join_policy"' in html
    assert 'name="setting-greeting"' in html
    assert 'name="name"' not in html
    assert 'name="slug"' not in html
    assert "Rename" not in html and "Delete app" not in html
    assert "Archive" not in html
    token = _csrf(html)
    saved = client.post(
        "/a/sample-app/settings",
        data={
            "_csrf": token,
            "description": "Updated description",
            "join_policy": "invite_only",
            "setting-greeting": "Welcome",
        },
    )
    assert saved.status_code == 302
    row = db.execute("SELECT description, join_policy, name, slug FROM apps WHERE id = ?", (app_id,)).fetchone()
    assert row["description"] == "Updated description"
    assert row["join_policy"] == "invite_only"
    assert row["name"] == "Sample App" and row["slug"] == "sample-app"
    stored = db.execute("SELECT value FROM app_settings WHERE app_id = ? AND key = 'greeting'", (app_id,)).fetchone()
    assert stored["value"] == '"Welcome"'
    disabled = client.post(
        "/a/sample-app/settings",
        data={"_csrf": token, "action": "disable"},
    )
    assert disabled.status_code == 302
    assert disabled.headers["Location"].endswith("/apps")
    assert db.execute("SELECT disabled_at FROM apps WHERE id = ?", (app_id,)).fetchone()["disabled_at"]
    apps_page = client.get("/apps").get_data(as_text=True)
    assert "Disabled apps" in apps_page
    assert f"/apps/{app_id}/enable" in apps_page
    assert client.get("/a/sample-app").status_code == 404
    enabled = client.post(f"/apps/{app_id}/enable", data={"_csrf": token})
    assert enabled.status_code == 302
    assert enabled.headers["Location"].endswith("/a/sample-app")
    restored = client.get("/a/sample-app/settings").get_data(as_text=True)
    assert "Welcome" in restored
    assert "Updated description" in restored


def test_general_settings_require_permission_and_validate(
    app: Flask, client: FlaskClient, db, monkeypatch
) -> None:
    _setup(app, client, db, monkeypatch)
    assert client.get("/a/missing/settings").status_code == 404
    token = _csrf(client.get("/a/sample-app/settings").get_data(as_text=True))
    bad = client.post(
        "/a/sample-app/settings",
        data={
            "_csrf": token,
            "description": "x" * 1001,
            "join_policy": "closed",
            "setting-greeting": "Hi",
        },
    )
    assert bad.status_code == 302
    member = app.test_client()
    token = _csrf(member.get("/register").get_data(as_text=True))
    member.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Member",
            "email": "member@example.com",
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )
    with transaction(db):
        app_id = db.execute("SELECT id FROM apps WHERE definition_key = 'sample-app'").fetchone()["id"]
        user_id = db.execute("SELECT id FROM users WHERE email = 'member@example.com'").fetchone()["id"]
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_id, user_id),
        )
    assert member.get("/a/sample-app/settings").status_code == 403
