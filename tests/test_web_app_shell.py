from __future__ import annotations

import re
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def test_app_shell_renders_navigation_slots_and_guards(
    app: Flask, client: FlaskClient, db, monkeypatch
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(db, [str(FIXTURE_PACKAGES)], kernel_version="0.4.0")["errors"] == []
    with app.app_context():
        load_extensions(app)
    page = client.get("/register")
    token = _csrf(page.get_data(as_text=True))
    assert client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner",
            "email": "owner@example.com",
            "password": "a long password",
            "confirm_password": "a long password",
        },
    ).status_code == 302
    catalog = client.get("/apps/catalog").get_data(as_text=True)
    token = _csrf(catalog)
    installed = client.post("/apps/catalog/sample-app/install", data={"_csrf": token})
    assert installed.status_code == 302
    assert installed.headers["Location"].endswith("/a/sample-app")
    response = client.get("/a/sample-app")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Sample App" in html
    assert "Sample app landing" in html
    assert "Sample module slot" in html
    assert "Sample" in html
    assert '<span class="badge" title="Sample App Package">v2.0.0</span>' in html
    assert '<span class="badge"></span>' not in html
    assert 'Sample App Package 2.0.0' not in html
    assert 'href="/a/sample-app/sample-app"' in html
    assert 'aria-current="page"' in html or 'href="/a/sample-app"' in html
    assert "app_nav" not in html
    assert 'href="/a/sample-app/settings"' in html
    assert 'href="/a/sample-app/access"' in html
    assert 'href="/a/sample-app/packages"' in html
    # Disabled module contributions disappear even if an installed app remains.
    with transaction(db):
        db.execute("UPDATE modules SET enabled = 0 WHERE key = 'sample'")
    degraded = client.get("/a/sample-app").get_data(as_text=True)
    assert "Sample module slot" not in degraded
    assert "Sample app landing" in degraded
    with transaction(db):
        db.execute("UPDATE modules SET enabled = 1 WHERE key = 'sample'")
    # Hidden users and disabled apps return 404.
    with transaction(db):
        user_id = db.execute("SELECT id FROM users WHERE email = 'owner@example.com'").fetchone()["id"]
        app_id = db.execute("SELECT id FROM apps WHERE definition_key = 'sample-app'").fetchone()["id"]
        db.execute(
            "INSERT INTO app_visibility (app_id, user_id, visible, updated_at) VALUES (?, ?, 0, 'now')",
            (app_id, user_id),
        )
    assert client.get("/a/sample-app").status_code == 200  # owner retains settings access
    with transaction(db):
        db.execute("UPDATE apps SET disabled_at = 'now' WHERE id = ?", (app_id,))
    assert client.get("/a/sample-app").status_code == 404
