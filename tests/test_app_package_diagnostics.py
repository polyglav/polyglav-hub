from __future__ import annotations

from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.catalog import replace_dependencies
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _setup(app: Flask, client: FlaskClient, csrf: str, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(db, [str(FIXTURE_PACKAGES)], kernel_version="0.3.0")["errors"] == []
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": "a long password",
            "display_name": "Owner",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert registered.status_code == 201
    owner = registered.get_json()["data"]["user"]
    installed = client.post(
        "/api/v1/app-definitions/sample-app/install",
        headers={"X-CSRF-Token": csrf},
    )
    assert installed.status_code == 201
    app_data = installed.get_json()["data"]["app"]
    with transaction(db):
        other = create_user(db, "other@example.com", "Other", "a long password")
        other_app = install_app(
            db,
            other["id"],
            {"key": "other", "name": "Other", "slug": "other", "join_policy": "open"},
        )
        replace_dependencies(db, "app", other_app["id"], {"sample": ">=1.0.0,<2.0.0"})
    return owner, app_data, other, other_app


def test_app_package_diagnostics_read_only_and_sanitized(
    app: Flask, client: FlaskClient, csrf: str, db, monkeypatch
) -> None:
    owner, app_data, other, other_app = _setup(app, client, csrf, db, monkeypatch)
    assert client.get(f"/api/v1/apps/{app_data['id']}/packages").status_code == 200
    response = client.get(f"/api/v1/apps/{app_data['id']}/packages")
    data = response.get_json()["data"]
    assert data["healthy"] is True
    assert data["diagnostics"] == []
    assert data["definition"]["key"] == "sample-app"
    assert data["definition"]["installed_version"] == "2.0.0"
    assert data["definition"]["catalog_version"] == "2.0.0"
    package = data["definition"]["package"]
    assert package["key"] == "sample-app-pkg"
    assert package["source"] == "local"
    for forbidden in ("manifest_path", "entry", "migrations_path"):
        assert forbidden not in package
        assert forbidden not in data["diagnostics"]
    assert len(data["modules"]) == 1
    module = data["modules"][0]
    assert module["key"] == "sample"
    assert module["version"] == "1.0.0"
    assert module["enabled"] is True
    assert module["constraint"] == ">=1.0.0,<2.0.0"
    assert module["satisfied"] is True
    assert module["package"]["key"] == "sample-module"
    assert "manifest_path" not in module["package"]
    reverse_ids = {item["owner_key"] for item in data["reverse_dependents"]}
    assert other_app["id"] not in reverse_ids
    assert app_data["id"] in reverse_ids
    assert "sample-app" in reverse_ids
    with transaction(db):
        db.execute("UPDATE modules SET version = '2.0.0' WHERE key = 'sample'")
    degraded = client.get(f"/api/v1/apps/{app_data['id']}/packages").get_json()["data"]
    assert degraded["healthy"] is False
    assert degraded["modules"][0]["satisfied"] is False
    assert degraded["diagnostics"][0]["code"] == "module_incompatible"
    with transaction(db):
        db.execute("UPDATE modules SET version = '1.0.0', enabled = 0 WHERE key = 'sample'")
    disabled = client.get(f"/api/v1/apps/{app_data['id']}/packages").get_json()["data"]
    assert disabled["healthy"] is False
    assert disabled["diagnostics"][0]["code"] == "module_disabled"

    # Cross-app and anonymous callers never see this app's diagnostics.
    outsider_client = app.test_client()
    out_csrf = outsider_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    assert outsider_client.post(
        "/api/v1/auth/login",
        json={"email": "other@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": out_csrf},
    ).status_code == 200
    assert outsider_client.get(f"/api/v1/apps/{app_data['id']}/packages").status_code == 403
    assert app.test_client().get(f"/api/v1/apps/{app_data['id']}/packages").status_code == 401
    assert owner["id"] != other["id"]
