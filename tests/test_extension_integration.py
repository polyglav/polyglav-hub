from __future__ import annotations

import json
import shutil
from pathlib import Path

from flask import Flask

from polyglav_hub.db import transaction
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.catalog import get_module, get_package
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _copy_packages(tmp_path: Path) -> Path:
    target = tmp_path / "packages"
    shutil.copytree(FIXTURE_PACKAGES, target)
    return target


def test_extension_dependency_lifecycle_and_route_isolation(
    app: Flask, db, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    packages = _copy_packages(tmp_path)
    assert sync_catalog(db, [str(packages)], kernel_version="0.3.0")["errors"] == []
    with app.app_context():
        load_extensions(app)
    client = app.test_client()
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    owner = client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": "a long password",
            "display_name": "Owner",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert owner.status_code == 201
    installed = client.post(
        "/api/v1/app-definitions/sample-app/install",
        headers={"X-CSRF-Token": csrf},
    )
    assert installed.status_code == 201
    app_data = installed.get_json()["data"]["app"]
    assert client.get("/a/sample-app/sample-app/ping").status_code == 200
    outsider = app.test_client()
    outsider_csrf = outsider.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    assert outsider.post(
        "/api/v1/auth/register",
        json={
            "email": "outsider@example.com",
            "password": "a long password",
            "display_name": "Outsider",
        },
        headers={"X-CSRF-Token": outsider_csrf},
    ).status_code == 201
    assert outsider.get("/a/sample-app/sample-app/ping").status_code == 403
    assert app.test_client().get("/a/sample-app/sample-app/ping").status_code == 401

    # Incompatible module candidate updates are blocked before catalog writes or migrations.
    manifest_path = packages / "sample-module" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["version"] = "2.0.0"
    manifest["modules"][0]["version"] = "2.0.0"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    migration = packages / "sample-module" / "migrations" / "0002_v2.sql"
    migration.write_text("CREATE TABLE sample_v2_should_not_exist (id TEXT PRIMARY KEY);\n", encoding="utf-8")
    blocked_sync = sync_catalog(db, [str(packages)], kernel_version="0.3.0")
    assert blocked_sync["packages"] == ["sample-app-pkg"]
    codes = [item["code"] for item in blocked_sync["errors"]]
    assert codes.count("update_blocked") == 2
    assert get_module(db, "sample")["version"] == "1.0.0"
    assert get_package(db, "sample-module")["version"] == "1.0.0"
    assert not db.execute(
        "SELECT name FROM sqlite_master WHERE name = 'sample_v2_should_not_exist'"
    ).fetchone()
    blocked_module_disable = client.post(
        "/api/v1/extensions/modules/sample/disable",
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked_module_disable.status_code == 409
    blocked_package_disable = client.post(
        "/api/v1/extensions/packages/sample-app-pkg/disable",
        headers={"X-CSRF-Token": csrf},
    )
    assert blocked_package_disable.status_code == 409

    disabled = client.post(
        f"/api/v1/apps/{app_data['id']}/disable",
        headers={"X-CSRF-Token": csrf},
    )
    assert disabled.status_code == 200
    assert client.get("/a/sample-app/sample-app/ping").status_code == 404
    assert client.get("/a/sample-app/packages/sample-app-pkg/static/app.txt").status_code == 404
    enabled = client.post(
        f"/api/v1/apps/{app_data['id']}/enable",
        headers={"X-CSRF-Token": csrf},
    )
    assert enabled.status_code == 200
    assert client.get("/a/sample-app/sample-app/ping").status_code == 200
    diagnostics = client.get(f"/api/v1/apps/{app_data['id']}/packages")
    assert diagnostics.status_code == 200
    assert diagnostics.get_json()["data"]["healthy"] is True
    assert outsider.get(f"/api/v1/apps/{app_data['id']}/packages").status_code == 403

    # A changed package migration checksum rejects the sync without replacing catalog state.
    manifest["version"] = "1.0.0"
    manifest["modules"][0]["version"] = "1.0.0"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    migration.unlink()
    base_migration = packages / "sample-module" / "migrations" / "0001_sample.sql"
    base_migration.write_text(
        base_migration.read_text(encoding="utf-8") + "-- changed\n", encoding="utf-8"
    )
    checksum_failure = sync_catalog(db, [str(packages)], kernel_version="0.3.0")
    assert checksum_failure["packages"] == ["sample-app-pkg"]
    assert checksum_failure["errors"][0]["code"] == "migration_error"
    assert "checksum mismatch" in checksum_failure["errors"][0]["message"]
    with transaction(db):
        assert db.execute("SELECT COUNT(*) FROM app_settings WHERE app_id = ?", (app_data["id"],)).fetchone()[0] == 0
