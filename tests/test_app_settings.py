from __future__ import annotations

import json
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions.catalog import (
    upsert_app_definition,
    upsert_module,
    upsert_package,
)
from polyglav_hub.extensions.manifest import validate_package_manifest


def _seed(db, tmp_path: Path):
    root = tmp_path / "packages"
    blocks_dir = root / "blocks"
    blocks_dir.mkdir(parents=True)
    blocks_manifest = validate_package_manifest(
        {
            "key": "blocks",
            "name": "Blocks",
            "version": "1.0.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.13.0",
            "entry": "entry.py:register",
            "modules": [{"key": "blocks", "name": "Blocks", "version": "1.0.0"}],
        },
        source="local",
    )
    app_dir = root / "pages-app"
    app_dir.mkdir(parents=True)
    app_manifest = validate_package_manifest(
        {
            "key": "pages-app",
            "name": "Pages App",
            "version": "2.0.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.13.0",
            "entry": "entry.py:register",
            "apps": [
                {
                    "key": "pages",
                    "name": "Pages",
                    "slug": "pages",
                    "version": "2.0.0",
                    "depends_on": {"blocks": ">=1.0.0,<2.0.0"},
                    "settings": {
                        "show_backlinks": {"type": "boolean", "default": True},
                        "title": {"type": "string", "default": "Pages"},
                        "page_width": {"type": "integer", "default": 800},
                        "zoom": {"type": "number"},
                    },
                }
            ],
        },
        source="local",
    )
    with transaction(db):
        upsert_package(db, blocks_manifest, str(blocks_dir / "manifest.json"))
        upsert_module(db, blocks_manifest["modules"][0])
        upsert_package(db, app_manifest, str(app_dir / "manifest.json"))
        upsert_app_definition(db, app_manifest["apps"][0])
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        app = install_from_catalog(db, owner["id"], "pages")
    return owner, app


def _register(client: FlaskClient, csrf: str, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "a long password",
            "display_name": "Owner",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["user"]


def test_declared_settings_defaults_validation_and_audit(
    client: FlaskClient, csrf: str, db, tmp_path: Path
) -> None:
    owner, app = _seed(db, tmp_path)
    with transaction(db):
        db.execute("UPDATE users SET is_admin = 1 WHERE id = ?", (owner["id"],))
    response = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    got = client.get(f"/api/v1/apps/{app['id']}/settings")
    assert got.status_code == 200
    payload = got.get_json()["data"]
    assert payload["settings"] == {
        "show_backlinks": True,
        "title": "Pages",
        "page_width": 800,
    }
    assert payload["declared"]["zoom"]["type"] == "number"
    updated = client.patch(
        f"/api/v1/apps/{app['id']}/settings",
        json={"settings": {"show_backlinks": False, "page_width": 1024, "zoom": 1.5}},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200
    assert updated.get_json()["data"]["settings"] == {
        "show_backlinks": False,
        "title": "Pages",
        "page_width": 1024,
        "zoom": 1.5,
    }
    for payload in (
        {"settings": {"unknown": True}},
        {"settings": {"show_backlinks": "no"}},
        {"settings": {"page_width": True}},
        {"settings": {"page_width": 1.5}},
        {"settings": {"title": 12}},
        {"settings": "not-an-object"},
        {"not_settings": {}},
    ):
        rejected = client.patch(
            f"/api/v1/apps/{app['id']}/settings",
            json=payload,
            headers={"X-CSRF-Token": csrf},
        )
        assert rejected.status_code == 422, payload
        assert rejected.get_json()["error"]["code"] == "validation_error"
    rows = db.execute("SELECT key, value FROM app_settings ORDER BY key").fetchall()
    assert [(row["key"], json.loads(row["value"])) for row in rows] == [
        ("page_width", 1024),
        ("show_backlinks", False),
        ("zoom", 1.5),
    ]
    actions = [
        row["action"]
        for row in db.execute("SELECT action FROM audit_log ORDER BY rowid").fetchall()
        if row["action"].startswith("app.settings")
    ]
    assert actions == ["app.settings_updated"]


def test_settings_permissions_and_missing_definition(
    app: Flask, client: FlaskClient, csrf: str, db, tmp_path: Path
) -> None:
    owner, app_instance = _seed(db, tmp_path)
    with transaction(db):
        member = create_user(db, "member@example.com", "Member", "a long password")
        db.execute(
            """
            INSERT INTO memberships (app_id, user_id, role, created_at, updated_at)
            VALUES (?, ?, 'member', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')
            """,
            (app_instance["id"], member["id"]),
        )
        outsider = create_user(db, "outsider@example.com", "Out", "a long password")
    assert client.get(f"/api/v1/apps/{app_instance['id']}/settings").status_code == 401
    member_client = app.test_client()
    csrf_member = member_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    assert member_client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": csrf_member},
    ).status_code == 200
    assert member_client.get(f"/api/v1/apps/{app_instance['id']}/settings").status_code == 403
    assert member_client.patch(
        f"/api/v1/apps/{app_instance['id']}/settings",
        json={"settings": {"title": "No"}},
        headers={"X-CSRF-Token": csrf_member},
    ).status_code == 403
    outsider_client = app.test_client()
    csrf_out = outsider_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    assert outsider_client.post(
        "/api/v1/auth/login",
        json={"email": "outsider@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": csrf_out},
    ).status_code == 200
    assert outsider_client.get(f"/api/v1/apps/{app_instance['id']}/settings").status_code == 403
    assert member_client.get("/api/v1/apps/missing/settings").status_code == 404
