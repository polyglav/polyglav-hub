from __future__ import annotations

import json
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.catalog import dependency_map
from polyglav_hub.extensions.sync import sync_catalog


def _write(root: Path, name: str, manifest: dict) -> None:
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def _module_manifest(version: str = "1.0.0") -> dict:
    return {
        "key": "blocks",
        "name": "Blocks",
        "version": version,
        "api_version": 1,
        "kernel_version": ">=0.3.0,<0.11.0",
        "entry": "entry.py:register",
        "modules": [{"key": "blocks", "name": "Blocks", "version": version}],
    }


def _app_manifest(version: str = "2.0.0", depends=None, join_policy: str = "open") -> dict:
    return {
        "key": "pages-app",
        "name": "Pages App",
        "version": version,
        "api_version": 1,
        "kernel_version": ">=0.3.0,<0.11.0",
        "entry": "entry.py:register",
        "apps": [
            {
                "key": "pages",
                "slug": "pages",
                "name": "Pages",
                "version": version,
                "description": "Nested pages",
                "icon": "note",
                "join_policy": join_policy,
                "depends_on": {"blocks": ">=1.0.0,<2.0.0"} if depends is None else depends,
                "permissions": ["pages.read"],
                "settings": {"show_backlinks": {"type": "boolean", "default": True}},
                "nav": [{"key": "pages", "label": "Pages", "route": "/pages", "icon": "note"}],
            }
        ],
    }


def _seed_catalog(db, tmp_path: Path, monkeypatch, *, module: bool = True, app: bool = True):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    root = tmp_path / "packages"
    if module:
        _write(root, "blocks", _module_manifest())
    if app:
        _write(root, "pages-app", _app_manifest())
    return sync_catalog(db, [str(root)], kernel_version="0.3.0")


def test_app_definition_catalog_and_install_flow(
    client: FlaskClient, csrf: str, db, tmp_path: Path, monkeypatch
) -> None:
    result = _seed_catalog(db, tmp_path, monkeypatch)
    assert result["errors"] == []
    assert client.get("/api/v1/app-definitions").status_code == 401
    register = client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": "a long password",
            "display_name": "Owner",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert register.status_code == 201
    catalog = client.get("/api/v1/app-definitions")
    assert catalog.status_code == 200
    definition = catalog.get_json()["data"]["app_definitions"][0]
    assert definition["key"] == "pages"
    assert definition["version"] == "2.0.0"
    assert definition["join_policy"] == "open"
    assert definition["installed"] is False
    assert definition["installable"] is True
    assert definition["diagnostics"] == []
    assert definition["depends_on"] == {"blocks": ">=1.0.0,<2.0.0"}
    assert "manifest" not in definition
    installed = client.post(
        "/api/v1/app-definitions/pages/install",
        headers={"X-CSRF-Token": csrf},
    )
    assert installed.status_code == 201
    app_data = installed.get_json()["data"]["app"]
    assert app_data["name"] == "Pages"
    assert app_data["slug"] == "pages"
    assert app_data["definition_version"] == "2.0.0"
    assert app_data["install_origin"] == "catalog"
    assert app_data["role"] == "owner"
    assert dependency_map(db, "app", app_data["id"]) == {"blocks": ">=1.0.0,<2.0.0"}
    again = client.get("/api/v1/app-definitions").get_json()["data"]["app_definitions"][0]
    assert again["installed"] is True
    assert again["installed_app_id"] == app_data["id"]
    assert again["installable"] is False
    duplicate = client.post(
        "/api/v1/app-definitions/pages/install",
        headers={"X-CSRF-Token": csrf},
    )
    assert duplicate.status_code == 409
    assert duplicate.get_json()["error"]["details"]["field"] == "definition_key"
    listed = client.get("/api/v1/apps").get_json()["data"]["apps"]
    assert [item["id"] for item in listed] == [app_data["id"]]
    actions = [
        row["action"]
        for row in db.execute("SELECT action FROM audit_log ORDER BY rowid").fetchall()
    ]
    assert actions[-1] == "app.installed"
    assert client.post(
        "/api/v1/app-definitions/missing/install",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 404


def test_install_blocked_by_missing_or_disabled_dependencies(
    client: FlaskClient, csrf: str, db, tmp_path: Path, monkeypatch
) -> None:
    _seed_catalog(db, tmp_path, monkeypatch, module=False, app=True)
    assert client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": "a long password",
            "display_name": "Owner",
        },
        headers={"X-CSRF-Token": csrf},
    ).status_code == 201
    definition = client.get("/api/v1/app-definitions").get_json()["data"]["app_definitions"][0]
    assert definition["installable"] is False
    assert definition["diagnostics"][0]["code"] == "module_missing"
    blocked = client.post(
        "/api/v1/app-definitions/pages/install",
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked.status_code == 409
    assert blocked.get_json()["error"]["details"]["diagnostics"][0]["module_key"] == "blocks"
    assert client.post(
        "/api/v1/app-definitions/missing/install",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 404
    assert client.post(
        "/api/v1/app-definitions/pages/install",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 409
    assert client.get("/api/v1/apps").get_json()["data"]["apps"] == []
    with transaction(db):
        assert db.execute("SELECT COUNT(*) FROM apps").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM extension_dependencies WHERE owner_kind = 'app'").fetchone()[0] == 0


def test_install_blocked_by_disabled_package_or_pending_migrations(
    client: FlaskClient, csrf: str, db, tmp_path: Path, monkeypatch
) -> None:
    _seed_catalog(db, tmp_path, monkeypatch)
    assert client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": "a long password",
            "display_name": "Owner",
        },
        headers={"X-CSRF-Token": csrf},
    ).status_code == 201
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 0 WHERE key = 'blocks'")
    blocked = client.post(
        "/api/v1/app-definitions/pages/install",
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked.status_code == 409
    assert blocked.get_json()["error"]["details"]["diagnostics"][0]["code"] == "module_disabled"
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 1 WHERE key = 'blocks'")
        # A package migration directory whose recorded state is missing blocks installation.
        directory = tmp_path / "packages" / "pages-app" / "migrations"
        directory.mkdir(parents=True)
        (directory / "0001_app.sql").write_text(
            "CREATE TABLE app_probe (id TEXT PRIMARY KEY);\n", encoding="utf-8"
        )
        db.execute(
            "UPDATE packages SET migrations_path = 'migrations' WHERE key = 'pages-app'"
        )
    pending = client.post(
        "/api/v1/app-definitions/pages/install",
        headers={"X-CSRF-Token": csrf},
    )
    assert pending.status_code == 409
    assert pending.get_json()["error"]["details"]["pending"] == ["0001_app"]
