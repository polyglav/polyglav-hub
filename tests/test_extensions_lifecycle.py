from __future__ import annotations

import sqlite3

import pytest
from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.catalog import (
    replace_dependencies,
    upsert_app_definition,
    upsert_module,
    upsert_package,
)
from polyglav_hub.extensions.lifecycle import (
    disable_module,
    disable_package,
    enable_module,
    enable_package,
)
from polyglav_hub.extensions.manifest import validate_package_manifest


def _store(db: sqlite3.Connection, kind: str, key: str, *, depends_on=None) -> None:
    if kind == "module":
        manifest = validate_package_manifest(
            {
                "key": f"{key}-pkg",
                "name": key.title(),
                "version": "1.0.0",
                "api_version": 1,
                "kernel_version": ">=0.3.0,<0.11.0",
                "entry": "entry.py:register",
                "modules": [
                    {
                        "key": key,
                        "name": key.title(),
                        "version": "1.0.0",
                        "depends_on": depends_on or {},
                    }
                ],
            }
        )
        with transaction(db):
            upsert_package(db, manifest, f"/tmp/{manifest['key']}/manifest.json")
            upsert_module(db, manifest["modules"][0])
        return
    manifest = validate_package_manifest(
        {
            "key": f"{key}-app",
            "name": key.title(),
            "version": "1.0.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.11.0",
            "entry": "entry.py:register",
            "apps": [
                {
                    "key": key,
                    "slug": key,
                    "name": key.title(),
                    "version": "1.0.0",
                    "depends_on": depends_on or {},
                }
            ],
        }
    )
    with transaction(db):
        upsert_package(db, manifest, f"/tmp/{manifest['key']}/manifest.json")
        upsert_app_definition(db, manifest["apps"][0])


def _seed(db: sqlite3.Connection, owner_id: str | None = None):
    _store(db, "module", "base")
    _store(db, "module", "blocks", depends_on={"base": ">=1.0.0,<2.0.0"})
    _store(db, "app", "pages", depends_on={"blocks": ">=1.0.0,<2.0.0"})
    with transaction(db):
        if owner_id is None:
            owner = create_user(db, "owner@example.com", "Owner", "a long password")
        else:
            owner = dict(db.execute("SELECT * FROM users WHERE id = ?", (owner_id,)).fetchone())
        app = install_app(
            db,
            owner["id"],
            {
                "key": "pages",
                "name": "Pages",
                "slug": "pages",
                "join_policy": "open",
            },
        )
        replace_dependencies(
            db,
            "app",
            app["id"],
            {"blocks": ">=1.0.0,<2.0.0", "base": ">=1.0.0,<2.0.0"},
        )
    return owner, app


def test_module_disable_safeguards(db: sqlite3.Connection) -> None:
    _seed(db)
    with pytest.raises(ApiError) as error:
        disable_module(db, "base")
    assert error.value.status == 409
    codes = {(item["owner_kind"], item["owner_key"]) for item in error.value.details["dependents"]}
    assert ("module", "blocks") in codes
    with pytest.raises(ApiError) as error:
        disable_module(db, "blocks")
    assert error.value.status == 409
    assert any(item["owner_kind"] == "app" for item in error.value.details["dependents"])
    with transaction(db):
        db.execute("DELETE FROM extension_dependencies WHERE owner_kind = 'app'")
    with transaction(db):
        assert disable_module(db, "blocks")["enabled"] is False
        assert disable_module(db, "base")["enabled"] is False
    with transaction(db):
        enable_module(db, "base")
        enabled = enable_module(db, "blocks")
    assert enabled["enabled"] is True

def test_module_enable_checks_package_and_dependencies(db: sqlite3.Connection) -> None:
    _seed(db)
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 0 WHERE key = 'blocks-pkg'")
    with pytest.raises(ApiError) as error:
        enable_module(db, "blocks")
    assert error.value.details["diagnostics"][0]["code"] == "package_disabled"
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 1 WHERE key = 'blocks-pkg'")
        db.execute("UPDATE modules SET enabled = 0 WHERE key = 'base'")
    with pytest.raises(ApiError) as error:
        enable_module(db, "blocks")
    assert error.value.details["diagnostics"][0]["code"] == "module_disabled"
    with transaction(db):
        db.execute("DELETE FROM extension_dependencies WHERE owner_kind = 'app'")
        enable_module(db, "base")
        assert enable_module(db, "blocks")["enabled"] is True


def test_package_disable_safeguards(db: sqlite3.Connection) -> None:
    owner, app = _seed(db)
    with pytest.raises(ApiError) as error:
        disable_package(db, "pages-app")
    assert error.value.status == 409
    assert any(item["owner_kind"] == "app" for item in error.value.details["dependents"])
    with pytest.raises(ApiError) as error:
        disable_package(db, "blocks-pkg")
    assert error.value.status == 409
    with transaction(db):
        db.execute("DELETE FROM extension_dependencies WHERE owner_kind = 'app'")
        disabled = disable_package(db, "blocks-pkg")
    assert disabled["enabled"] is False
    with transaction(db):
        assert enable_package(db, "blocks-pkg")["enabled"] is True
    assert owner["id"] == app["owner_id"]


def test_lifecycle_api_permissions_and_audit(
    app: Flask, client: FlaskClient, csrf: str, db: sqlite3.Connection
) -> None:
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "email": "admin@example.com",
            "password": "a long password",
            "display_name": "Admin",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert registered.status_code == 201
    _seed(db, registered.get_json()["data"]["user"]["id"])
    catalog = client.get("/api/v1/extensions/packages")
    assert catalog.status_code == 200
    package = catalog.get_json()["data"]["packages"][0]
    assert "manifest_path" not in package
    assert "entry" not in package
    assert len(catalog.get_json()["data"]["dependencies"]) == 4
    blocked = client.post(
        "/api/v1/extensions/modules/blocks/disable",
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked.status_code == 409
    assert blocked.get_json()["error"]["details"]["dependents"]
    with transaction(db):
        db.execute("DELETE FROM extension_dependencies WHERE owner_kind = 'app'")
    assert client.post(
        "/api/v1/extensions/modules/blocks/disable",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 200
    assert client.post(
        "/api/v1/extensions/modules/base/disable",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 200
    assert client.post(
        "/api/v1/extensions/modules/base/enable",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 200
    assert client.post(
        "/api/v1/extensions/modules/blocks/enable",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 200
    other = app.test_client()
    other_csrf = other.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    assert other.get("/api/v1/extensions/packages").status_code == 401
    other.post(
        "/api/v1/auth/register",
        json={
            "email": "member@example.com",
            "password": "a long password",
            "display_name": "Member",
        },
        headers={"X-CSRF-Token": other_csrf},
    )
    assert other.get("/api/v1/extensions/packages").status_code == 403
    assert other.post(
        "/api/v1/extensions/modules/base/disable",
        headers={"X-CSRF-Token": other_csrf},
    ).status_code == 403
    audit = db.execute("SELECT action FROM audit_log ORDER BY rowid").fetchall()
    assert "module.enabled" in [row["action"] for row in audit]
