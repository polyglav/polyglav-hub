from __future__ import annotations

import io
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.files import store_file
from polyglav_hub.domain.notifications import list_notifications, unread_count
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.context import ExtensionContext
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _seed(app: Flask, client: FlaskClient, csrf: str, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    sync_catalog(db, [str(FIXTURE_PACKAGES)], kernel_version="0.5.0")
    owner = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["user"]
    with transaction(db):
        member = create_user(db, "member@example.com", "Member", "a long password")
        app_row = install_from_catalog(db, owner["id"], "sample-app")
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_row["id"], member["id"]),
        )
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    context = ExtensionContext(registry, "sample-app-pkg")
    context.add_comment_target(
        {
            "key": "integration.target",
            "exists": lambda connection, app_id, target_id: target_id.startswith("doc-"),
            "can_access": lambda connection, app_id, target_id, user_id: True,
            "validate_anchor": lambda connection, app_id, target_id, anchor: anchor,
            "title": lambda connection, app_id, target_id: "Integration target",
            "url": lambda connection, app_id, target_id: "/a/sample-app",
        }
    )
    context.add_export_handler(
        {
            "key": "integration.data",
            "export": lambda connection, app_id: {"items": ["one"]},
            "import_": lambda connection, app_id, data, file_ids: {"integration.items": {"old": "new"}},
        }
    )
    return owner, member, app_row, registry


def test_comment_file_notification_integration(app: Flask, client: FlaskClient, csrf: str, db, monkeypatch) -> None:
    owner, member, app_row, registry = _seed(app, client, csrf, db, monkeypatch)
    uploaded = client.post(
        f"/api/v1/apps/{app_row['id']}/files",
        data={"file": (io.BytesIO(b"integrated"), "integrated.txt", "text/plain")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201
    file_id = uploaded.get_json()["data"]["file"]["id"]
    comment = client.post(
        f"/api/v1/apps/{app_row['id']}/comments",
        json={
            "target_type": "integration.target",
            "target_id": "doc-1",
            "body": "Mention @member@example.com",
            "attachment_ids": [file_id],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert comment.status_code == 201
    comment_id = comment.get_json()["data"]["comment"]["id"]
    assert unread_count(db, member["id"]) == 1
    assert list_notifications(db, member["id"])[0]["type"] == "comment.mention"
    member_client = app.test_client()
    member_csrf = member_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    member_client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": member_csrf},
    )
    reply = member_client.post(
        f"/api/v1/apps/{app_row['id']}/comments",
        json={
            "target_type": "integration.target",
            "target_id": "doc-1",
            "body": "Reply @owner@example.com",
            "parent_id": comment_id,
            "attachment_ids": [file_id],
        },
        headers={"X-CSRF-Token": member_csrf},
    )
    assert reply.status_code == 201
    assert unread_count(db, owner["id"]) == 1
    assert list_notifications(db, owner["id"])[0]["type"] == "comment.reply"
    assert member_client.get(f"/api/v1/apps/{app_row['id']}/files/{file_id}").data == b"integrated"
    assert member_client.delete(
        f"/api/v1/apps/{app_row['id']}/files/{file_id}",
        headers={"X-CSRF-Token": member_csrf},
    ).status_code == 200
    listed = client.get(
        f"/api/v1/apps/{app_row['id']}/comments?target_type=integration.target&target_id=doc-1"
    )
    assert all(item["attachments"] == [] for item in listed.get_json()["data"]["comments"])
    assert member["email"] == "member@example.com"
    assert registry.get_active_contribution("comment_targets", "integration.target")


def test_inactive_import_hook_rolls_back_app_and_files(
    app: Flask, client: FlaskClient, csrf: str, db, monkeypatch
) -> None:
    owner, member, app_row, registry = _seed(app, client, csrf, db, monkeypatch)
    with transaction(db):
        stored = store_file(
            db, app_row["id"], owner["id"], "rollback.txt", "text/plain", b"rollback",
            data_dir=app.config["DATA_DIR"], max_bytes=1000,
        )
    files_root = Path(app.config["DATA_DIR"]) / "files"
    before_files = {path for path in files_root.rglob("*") if path.is_file()}
    exported = client.get(f"/api/v1/apps/{app_row['id']}/export")
    assert exported.status_code == 200
    archive = exported.data
    # Remove installed instance directly; subsequent import would hit the inactive hook.
    from tests.test_import import _remove_app

    with transaction(db):
        _remove_app(db, app_row["id"])
    registry.set_active_checker(lambda key: False)
    response = client.post(
        "/api/v1/apps/import",
        data={"file": (io.BytesIO(archive), "app.zip")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert response.status_code == 409
    assert db.execute("SELECT COUNT(*) FROM apps WHERE definition_key = 'sample-app'").fetchone()[0] == 0
    assert db.execute("SELECT COUNT(*) FROM files WHERE filename = 'rollback.txt'").fetchone()[0] == 0
    after_files = {path for path in files_root.rglob("*") if path.is_file()}
    assert after_files == before_files
