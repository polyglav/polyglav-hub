from __future__ import annotations

import re

from flask import Flask
from flask.testing import FlaskClient

from tests.test_web_apps import _seed_packages


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _register(client: FlaskClient, email: str) -> None:
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201


def test_install_catalog_hide_show_and_manage(
    app: Flask, client: FlaskClient, db, tmp_path, monkeypatch
) -> None:
    _seed_packages(db, tmp_path, monkeypatch)
    _register(client, "owner@example.com")
    catalog = client.get("/apps/catalog").get_data(as_text=True)
    token = _csrf(catalog)
    client.post("/apps/catalog/pages/install", data={"_csrf": token})
    catalog = client.get("/apps/catalog").get_data(as_text=True)
    assert 'aria-label="Hide"' in catalog
    assert 'aria-label="Manage"' in catalog
    assert 'aria-label="Open app"' in catalog
    assert "/a/pages/settings" in catalog
    app_row = db.execute("SELECT id FROM apps WHERE definition_key = 'pages'").fetchone()
    hidden = client.post(
        f"/apps/{app_row['id']}/hide", data={"_csrf": token}, follow_redirects=True
    )
    assert "App hidden." in hidden.get_data(as_text=True)
    assert db.execute(
        "SELECT visible FROM app_visibility WHERE app_id = ?", (app_row["id"],)
    ).fetchone()[0] == 0
    assert "Pages" not in client.get("/apps").get_data(as_text=True)
    hidden_catalog = client.get("/apps/catalog").get_data(as_text=True)
    assert 'aria-label="Show"' in hidden_catalog and 'title="Hidden"' in hidden_catalog
    assert "/a/pages/settings" in hidden_catalog
    shown = client.post(
        f"/apps/{app_row['id']}/show", data={"_csrf": token}, follow_redirects=True
    )
    assert "App shown." in shown.get_data(as_text=True)
    assert "Pages" in client.get("/apps").get_data(as_text=True)
    assert client.get("/a/pages").status_code == 200
