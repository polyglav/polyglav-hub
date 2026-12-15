from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.comments import create_comment
from polyglav_hub.domain.files import store_file
from polyglav_hub.domain.uninstall import uninstall_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.context import ExtensionContext
from polyglav_hub.extensions.dependencies import catalog_definitions
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _setup(app: Flask, client: FlaskClient, csrf: str, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(db, [str(FIXTURE_PACKAGES)], kernel_version="0.5.0")["errors"] == []
    owner = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["user"]
    with transaction(db):
        admin = create_user(db, "admin@example.com", "Admin", "a long password")
        app_row = install_from_catalog(db, owner["id"], "sample-app")
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'admin', 'now', 'now')",
            (app_row["id"], admin["id"]),
        )
        stored = store_file(
            db, app_row["id"], owner["id"], "note.txt", "text/plain", b"uninstall file",
            data_dir=app.config["DATA_DIR"], max_bytes=1000,
        )
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    context = ExtensionContext(registry, "sample-app-pkg")
    context.add_comment_target(
        {
            "key": "sample.comment",
            "exists": lambda connection, app_id, target_id: True,
            "can_access": lambda connection, app_id, target_id, user_id: True,
            "validate_anchor": lambda connection, app_id, target_id, anchor: anchor,
            "title": lambda connection, app_id, target_id: "Target",
            "url": lambda connection, app_id, target_id: "/target",
        }
    )
    cleaned = []
    context.add_uninstall_handler({"key": "test.cleanup", "cleanup": lambda connection, app_id: cleaned.append(app_id)})
    with app.app_context(), transaction(db):
        create_comment(db, app_row["id"], owner["id"], "sample.comment", "t1", "Comment", attachment_ids=[stored["id"]])
    return owner, admin, app_row, stored, app, registry, cleaned


def test_uninstall_api_removes_data_and_files_and_keeps_definition(
    app: Flask, client: FlaskClient, csrf: str, db, monkeypatch
) -> None:
    owner, admin, app_row, stored, app_obj, registry, cleaned = _setup(app, client, csrf, db, monkeypatch)
    file_path = Path(app.config["DATA_DIR"]) / "files" / app_row["id"] / stored["id"]
    assert file_path.is_file()
    assert client.post(
        f"/api/v1/apps/{app_row['id']}/uninstall", json={}, headers={"X-CSRF-Token": csrf}
    ).status_code == 422
    wrong = client.post(
        f"/api/v1/apps/{app_row['id']}/uninstall",
        json={"confirm_slug": "wrong", "archive_confirmed": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert wrong.status_code == 422
    unconfirmed = client.post(
        f"/api/v1/apps/{app_row['id']}/uninstall",
        json={"confirm_slug": "sample-app", "archive_confirmed": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert unconfirmed.status_code == 422
    admin_client = app.test_client()
    admin_csrf = admin_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    admin_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert admin_client.post(
        f"/api/v1/apps/{app_row['id']}/uninstall",
        json={"confirm_slug": "sample-app", "archive_confirmed": True},
        headers={"X-CSRF-Token": admin_csrf},
    ).status_code == 403
    removed = client.post(
        f"/api/v1/apps/{app_row['id']}/uninstall",
        json={"confirm_slug": "sample-app", "archive_confirmed": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert removed.status_code == 200
    assert removed.get_json()["data"]["ok"] is True
    assert cleaned == [app_row["id"]]
    assert not file_path.exists()
    assert db.execute("SELECT COUNT(*) FROM apps WHERE id = ?", (app_row["id"],)).fetchone()[0] == 0
    for table in ("comments", "revisions", "files", "memberships", "app_settings", "search_documents"):
        assert db.execute(f"SELECT COUNT(*) FROM {table} WHERE app_id = ?", (app_row["id"],)).fetchone()[0] == 0
    definition = catalog_definitions(db)[0]
    assert definition["key"] == "sample-app"
    assert definition["installed"] is False
    assert definition["installable"] is True
    actions = db.execute("SELECT action FROM audit_log ORDER BY rowid").fetchall()
    assert actions[-1]["action"] == "app.uninstalled"
    # Reinstall after uninstall succeeds with a fresh app id.
    with transaction(db):
        reinstalled = install_from_catalog(db, owner["id"], "sample-app")
    assert reinstalled["id"] != app_row["id"]
    assert reinstalled["slug"] == "sample-app"
    assert owner["id"] != admin["id"]


def test_uninstall_rolls_back_when_hook_fails_and_web_controls(
    app: Flask, client: FlaskClient, csrf: str, db, monkeypatch
) -> None:
    owner, admin, app_row, stored, app_obj, registry, cleaned = _setup(app, client, csrf, db, monkeypatch)

    def fail(connection, app_id):
        raise RuntimeError("cleanup failed")

    ExtensionContext(registry, "sample-app-pkg").add_uninstall_handler({"key": "fail.cleanup", "cleanup": fail})
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError) as error:
            uninstall_app(
                db,
                app_row["id"],
                owner["id"],
                confirm_slug="sample-app",
                archive_confirmed=True,
            )
        assert error.value.status == 502
    assert db.execute("SELECT COUNT(*) FROM apps WHERE id = ?", (app_row["id"],)).fetchone()[0] == 1
    # The web General danger zone exposes uninstall only to owners.
    page = client.get("/a/sample-app/settings")
    html = page.get_data(as_text=True)
    assert "Uninstall app" in html
    token = _csrf(html)
    admin_client = app.test_client()
    admin_csrf = admin_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    admin_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    admin_html = admin_client.get("/a/sample-app/settings").get_data(as_text=True)
    assert "Uninstall app" not in admin_html
    rejected = client.post(
        "/a/sample-app/settings",
        data={
            "_csrf": token,
            "action": "uninstall",
            "confirm_slug": "sample-app",
            "archive_confirmed": "1",
        },
        follow_redirects=True,
    )
    assert rejected.status_code == 200
    assert "Uninstall cleanup failed" in rejected.get_data(as_text=True)
    assert db.execute("SELECT COUNT(*) FROM apps WHERE id = ?", (app_row["id"],)).fetchone()[0] == 1
