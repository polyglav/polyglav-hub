from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub import cli
from polyglav_hub.db import transaction
from polyglav_hub.domain.access_requests import request_app_access
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.audit import write_audit
from polyglav_hub.domain.comments import create_comment
from polyglav_hub.domain.files import store_file
from polyglav_hub.domain.invitations import create_invitation
from polyglav_hub.domain.notifications import create_notification
from polyglav_hub.domain.app_settings import set_app_settings
from polyglav_hub.domain.portability import export_app_archive
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.context import ExtensionContext
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _setup(app: Flask, client: FlaskClient, csrf: str, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(db, [str(FIXTURE_PACKAGES)], kernel_version="0.5.0")["errors"] == []
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    )
    owner = registered.get_json()["data"]["user"]
    with transaction(db):
        member = create_user(db, "member@example.com", "Member", "a long password")
        other = create_user(db, "other@example.com", "Other", "a long password")
        app_row = install_from_catalog(db, owner["id"], "sample-app")
        db.execute("UPDATE apps SET join_policy = 'invite_only' WHERE id = ?", (app_row["id"],))
        app_row["join_policy"] = "invite_only"
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_row["id"], member["id"]),
        )
        set_app_settings(db, app_row["id"], {"greeting": "Welcome"}, actor_id=owner["id"])
        stored = store_file(
            db, app_row["id"], owner["id"], "note.txt", "text/plain", b"secret-free attachment",
            data_dir=app.config["DATA_DIR"], max_bytes=1000,
        )
        write_audit(db, owner["id"], "audit.sensitive", "thing", "x", app_id=app_row["id"], details={"marker": "audit-only"})
        create_invitation(db, app_row["id"], owner["id"], "invite-secret@example.com", "member")
        create_notification(
            db, owner["id"], "test", "notification-only", actor_id=member["id"], app_id=app_row["id"], dedupe_window=0
        )
        request = request_app_access(db, app_row["id"], other["id"], "Please let me in")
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
    context.add_export_handler(
        {"key": "sample.export", "export": lambda connection, app_id: {"notes": ["exported"]}}
    )
    with app.app_context(), transaction(db):
        create_comment(
            db, app_row["id"], owner["id"], "sample.comment", "t1", "Comment with attachment",
            attachment_ids=[stored["id"]],
        )
        db.execute(
            """
            INSERT INTO revisions (id, app_id, target_type, target_id, revision_number, data_json, actor_id, reason, created_at)
            VALUES ('rev-1', ?, 'sample.comment', 't1', 1, '{"body":"old"}', ?, 'initial', '2026-01-01T00:00:00+00:00')
            """,
            (app_row["id"], owner["id"]),
        )
        db.execute(
            "INSERT INTO app_visibility (app_id, user_id, visible, updated_at) VALUES (?, ?, 0, 'now')",
            (app_row["id"], other["id"]),
        )
        db.execute(
            "INSERT INTO trash_entries (id, app_id, entity_type, entity_id, title, deleted_at) VALUES ('tr-1', ?, 'doc', 'x', 'Trash only', 'now')",
            (app_row["id"],),
        )
    return owner, member, other, app_row, stored, request, registry


def test_export_archive_contents_exclusions_hooks_and_permissions(
    app: Flask, client: FlaskClient, csrf: str, db, monkeypatch, tmp_path: Path
) -> None:
    owner, member, other, app_row, stored, request, registry = _setup(app, client, csrf, db, monkeypatch)
    with app.app_context():
        archive = export_app_archive(db, app_row["id"], data_dir=app.config["DATA_DIR"])
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        names = set(bundle.namelist())
        manifest = json.loads(bundle.read("manifest.json"))
        data = json.loads(bundle.read("data.json"))
        assert names == {"manifest.json", "data.json", f"files/{stored['id']}"}
        content = bundle.read(f"files/{stored['id']}")
    assert manifest["definition_key"] == "sample-app"
    assert manifest["definition_version"] == "2.0.0"
    assert manifest["excluded"] == [
        "secrets", "sessions", "api_tokens", "notifications", "invitations", "audit_log", "trash"
    ]
    assert hashlib.sha256(content).hexdigest() == data["files"][0]["sha256"]
    assert data["app"]["slug"] == "sample-app"
    assert data["app"]["description"] == "Fixture installable app"
    assert data["settings"] == [{"key": "greeting", "value": "Welcome"}]
    assert [item["email"] for item in data["memberships"]] == ["owner@example.com", "member@example.com"]
    assert data["access_requests"][0]["requester_email"] == "other@example.com"
    assert data["access_requests"][0]["status"] == "pending"
    assert data["comments"][0]["attachment_ids"] == [stored["id"]]
    assert data["revisions"][0]["revision_number"] == 1
    assert data["extensions"] == {"sample.export": {"notes": ["exported"]}}
    raw = archive.decode("latin-1", errors="ignore")
    for forbidden in ("audit-only", "notification-only", "invite-secret@example.com", "Trash only", "password_hash"):
        assert forbidden not in raw
    assert data["visibility"] == [{"email": "other@example.com", "visible": False}]
    registry.set_active_checker(lambda key: False)
    with app.app_context():
        without_hooks = export_app_archive(db, app_row["id"], data_dir=app.config["DATA_DIR"])
    with zipfile.ZipFile(io.BytesIO(without_hooks)) as bundle:
        assert json.loads(bundle.read("data.json"))["extensions"] == {}
    registry.set_active_checker(None)
    api_export = client.get(f"/api/v1/apps/{app_row['id']}/export")
    assert api_export.status_code == 200
    assert api_export.mimetype == "application/zip"
    assert "app-export-sample-app.zip" in api_export.headers["Content-Disposition"]
    member_client = app.test_client()
    member_csrf = member_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    member_client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert member_client.get(f"/api/v1/apps/{app_row['id']}/export").status_code == 403
    assert app.test_client().get(f"/api/v1/apps/{app_row['id']}/export").status_code == 401
    settings_page = client.get("/a/sample-app/settings").get_data(as_text=True)
    assert "/a/sample-app/export" in settings_page
    web_export = client.get("/a/sample-app/export")
    assert web_export.status_code == 200 and web_export.mimetype == "application/zip"
    # Corrupt disk content is rejected instead of exporting invalid data.
    file_path = Path(app.config["DATA_DIR"]) / "files" / app_row["id"] / stored["id"]
    file_path.write_bytes(b"corrupted")
    with app.app_context(), pytest.raises(ApiError) as error:
        export_app_archive(db, app_row["id"], data_dir=app.config["DATA_DIR"])
    assert error.value.status == 409
    file_path.write_bytes(content)
    config = tmp_path / "config.toml"
    config.write_text(
        f'data_dir = "{app.config["DATA_DIR"]}"\ndatabase = "{app.config["DATABASE"]}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("POLYGLAV_HUB_CONFIG", str(config))
    output = tmp_path / "export.zip"
    assert cli.main(["export", "--app", app_row["id"], "--out", str(output)]) == 0
    assert output.read_bytes().startswith(b"PK")
    assert member["email"] == "member@example.com"
    assert request["status"] == "pending"
