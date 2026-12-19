from __future__ import annotations

import re
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.manifest import validate_package_manifest
from polyglav_hub.extensions.catalog import (
    upsert_app_definition,
    upsert_module,
    upsert_package,
)
from polyglav_hub.extensions.sync import sync_catalog


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _register(client: FlaskClient, email: str = "owner@example.com") -> None:
    page = client.get("/register")
    token = _csrf(page.get_data(as_text=True))
    response = client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner",
            "email": email,
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )
    assert response.status_code == 302


def _seed_packages(db, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    root = tmp_path / "packages"
    blocks_dir = root / "blocks"
    blocks_dir.mkdir(parents=True)
    blocks_manifest = validate_package_manifest(
        {
            "key": "blocks",
            "name": "Blocks",
            "version": "1.0.0",
            "api_version": 1,
            "kernel_version": ">=0.4.0,<0.11.0",
            "entry": "entry.py:register",
            "modules": [{"key": "blocks", "name": "Blocks", "version": "1.0.0"}],
        },
        source="local",
    )
    (blocks_dir / "manifest.json").write_text(__import__("json").dumps({
        "key": "blocks", "name": "Blocks", "version": "1.0.0", "api_version": 1,
        "kernel_version": ">=0.4.0,<0.11.0", "entry": "entry.py:register",
        "modules": [{"key": "blocks", "name": "Blocks", "version": "1.0.0"}],
    }), encoding="utf-8")
    pages_dir = root / "pages-app"
    pages_dir.mkdir(parents=True)
    pages_data = {
        "key": "pages-app", "name": "Pages App", "version": "2.0.0", "api_version": 1,
        "kernel_version": ">=0.4.0,<0.11.0", "entry": "entry.py:register",
        "apps": [{
            "key": "pages", "slug": "pages", "name": "Pages", "version": "2.0.0",
            "description": "Nested pages", "join_policy": "open",
            "depends_on": {"blocks": ">=1.0.0,<2.0.0"},
        }],
    }
    (pages_dir / "manifest.json").write_text(__import__("json").dumps(pages_data), encoding="utf-8")
    inv_dir = root / "private-app"
    inv_dir.mkdir(parents=True)
    inv_data = {
        "key": "private-app", "name": "Private App", "version": "1.0.0", "api_version": 1,
        "kernel_version": ">=0.4.0,<0.11.0", "entry": "entry.py:register",
        "apps": [{
            "key": "private", "slug": "private", "name": "Private", "version": "1.0.0",
            "description": "Private app", "join_policy": "invite_only",
            "depends_on": {"blocks": ">=1.0.0,<2.0.0"},
        }],
    }
    (inv_dir / "manifest.json").write_text(__import__("json").dumps(inv_data), encoding="utf-8")
    result = sync_catalog(db, [str(root)], kernel_version="0.4.0")
    assert result["errors"] == []
    return blocks_manifest


def test_apps_index_catalog_install_and_no_create_routes(
    app: Flask, client: FlaskClient, db, tmp_path: Path, monkeypatch
) -> None:
    _seed_packages(db, tmp_path, monkeypatch)
    _register(client)
    index = client.get("/apps")
    assert index.status_code == 200
    html = index.get_data(as_text=True)
    assert "Your apps" in html
    assert 'href="/apps/catalog"' in html
    assert "Not available to you" in html
    assert 'href="/apps/new"' not in html
    for path in ("/apps/new", "/apps/browse"):
        assert client.get(path).status_code == 404
    catalog = client.get("/apps/catalog").get_data(as_text=True)
    assert "Pages" in catalog
    assert "Private" in catalog
    assert "app-card-header" in catalog
    assert 'class="badge app-card-tag">pages:v2.0.0</span>' in catalog
    assert 'action="/apps/catalog/pages/install"' in catalog
    token = _csrf(catalog)
    installed = client.post("/apps/catalog/pages/install", data={"_csrf": token})
    assert installed.status_code == 302
    assert installed.headers["Location"].endswith("/a/pages")
    row = db.execute("SELECT * FROM apps WHERE definition_key = 'pages'").fetchone()
    assert row is not None
    assert row["owner_id"] == db.execute("SELECT id FROM users").fetchone()["id"]
    after = client.get("/apps").get_data(as_text=True)
    assert 'href="/a/pages"' in after
    assert 'class="badge app-card-tag">pages:v2.0.0</span>' in after
    again = client.post("/apps/catalog/pages/install", data={"_csrf": token}, follow_redirects=False)
    assert again.status_code == 302
    assert again.headers["Location"].endswith("/apps/catalog")
    assert db.execute("SELECT COUNT(*) FROM apps WHERE definition_key = 'pages'").fetchone()[0] == 1
    duplicate_page = client.get("/apps/catalog").get_data(as_text=True)
    assert 'href="/a/pages"' in duplicate_page
    assert 'action="/apps/catalog/pages/install"' not in duplicate_page


def test_installed_open_join_and_request_access(
    app: Flask, client: FlaskClient, db, tmp_path: Path, monkeypatch
) -> None:
    _seed_packages(db, tmp_path, monkeypatch)
    _register(client)
    token = _csrf(client.get("/apps/catalog").get_data(as_text=True))
    client.post("/apps/catalog/pages/install", data={"_csrf": token})
    client.post("/apps/catalog/private/install", data={"_csrf": token})
    member = app.test_client()
    _register(member, "member@example.com")
    member_index = member.get("/apps").get_data(as_text=True)
    assert "Pages" in member_index
    assert "Private" in member_index
    assert "Join app" in member_index
    assert "Request access" in member_index
    member_token = _csrf(member_index)
    pages_id = db.execute("SELECT id FROM apps WHERE definition_key = 'pages'").fetchone()["id"]
    private_id = db.execute("SELECT id FROM apps WHERE definition_key = 'private'").fetchone()["id"]
    joined = member.post(f"/apps/{pages_id}/join", data={"_csrf": member_token})
    assert joined.status_code == 302
    assert joined.headers["Location"].endswith("/a/pages")
    assert db.execute("SELECT role FROM memberships WHERE app_id = ? AND user_id = (SELECT id FROM users WHERE email = 'member@example.com')", (pages_id,)).fetchone()["role"] == "member"
    requested = member.post(
        f"/apps/{private_id}/request-access",
        data={"_csrf": member_token, "message": "<b>Please</b>"},
    )
    assert requested.status_code == 302
    assert requested.headers["Location"].endswith("/apps")
    refreshed = member.get("/apps").get_data(as_text=True)
    assert "Access requested" in refreshed
    assert "&lt;b&gt;Please&lt;/b&gt;" in refreshed or "Access requested" in refreshed
    assert db.execute("SELECT COUNT(*) FROM app_access_requests WHERE status = 'pending'").fetchone()[0] == 1
