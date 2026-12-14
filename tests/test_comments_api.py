from __future__ import annotations

import io
import sqlite3

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions.context import ExtensionContext


def _setup(app: Flask, client: FlaskClient, csrf: str, db):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    )
    assert reg.status_code == 201
    owner = reg.get_json()["data"]["user"]
    with transaction(db):
        member = create_user(db, "member@example.com", "Member", "a long password")
        outsider = create_user(db, "out@example.com", "Out", "a long password")
        app_one = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages"})
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_one["id"], member["id"]),
        )
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    ExtensionContext(registry, "test-package").add_comment_target(
        {
            "key": "sample.comment",
            "exists": lambda connection, app_id, target_id: True,
            "can_access": lambda connection, app_id, target_id, user_id: True,
            "validate_anchor": lambda connection, app_id, target_id, anchor: anchor,
            "title": lambda connection, app_id, target_id: "Target",
            "url": lambda connection, app_id, target_id: "/target",
        }
    )
    uploaded = client.post(
        f"/api/v1/apps/{app_one['id']}/files",
        data={"file": (io.BytesIO(b"attachment"), "file.txt", "text/plain")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert uploaded.status_code == 201
    return owner, member, outsider, app_one, uploaded.get_json()["data"]["file"], registry


def test_comment_api_threads_attachments_moderation_and_isolation(
    app: Flask, client: FlaskClient, csrf: str, db
) -> None:
    owner, member, outsider, app_one, file, registry = _setup(app, client, csrf, db)
    assert client.get(
        f"/api/v1/apps/{app_one['id']}/comments?target_type=sample.comment&target_id=t1"
    ).get_json()["data"]["comments"] == []
    created = client.post(
        f"/api/v1/apps/{app_one['id']}/comments",
        json={
            "target_type": "sample.comment",
            "target_id": "t1",
            "body": "Initial @member@example.com",
            "anchor": {"line": 1},
            "attachment_ids": [file["id"]],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    comment = created.get_json()["data"]["comment"]
    assert comment["author"]["email"] == "owner@example.com"
    assert comment["attachments"][0]["id"] == file["id"]
    assert "storage_path" not in comment["attachments"][0]
    listed = client.get(
        f"/api/v1/apps/{app_one['id']}/comments?target_type=sample.comment&target_id=t1"
    )
    assert listed.status_code == 200
    assert listed.get_json()["data"]["comments"][0]["id"] == comment["id"]
    edited = client.patch(
        f"/api/v1/apps/{app_one['id']}/comments/{comment['id']}",
        json={"body": "Edited"},
        headers={"X-CSRF-Token": csrf},
    )
    assert edited.get_json()["data"]["comment"]["body"] == "Edited"
    resolved = client.post(
        f"/api/v1/apps/{app_one['id']}/comments/{comment['id']}/resolve",
        json={"resolved": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert resolved.get_json()["data"]["comment"]["status"] == "resolved"
    reopened = client.post(
        f"/api/v1/apps/{app_one['id']}/comments/{comment['id']}/resolve",
        json={"resolved": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert reopened.get_json()["data"]["comment"]["status"] == "open"
    attached = client.post(
        f"/api/v1/apps/{app_one['id']}/comments/{comment['id']}/attachments",
        json={"file_id": file["id"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert attached.status_code == 201
    detached = client.delete(
        f"/api/v1/apps/{app_one['id']}/comments/{comment['id']}/attachments/{file['id']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert detached.status_code == 200
    assert detached.get_json()["data"]["comment"]["attachments"] == []
    # A member cannot edit another user's comment; an admin/owner can moderate.
    member_client = app.test_client()
    member_csrf = member_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    assert member_client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": member_csrf},
    ).status_code == 200
    denied = member_client.patch(
        f"/api/v1/apps/{app_one['id']}/comments/{comment['id']}",
        json={"body": "Hack"},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert denied.status_code == 403
    moderated = client.patch(
        f"/api/v1/apps/{app_one['id']}/comments/{comment['id']}",
        json={"body": "Moderated"},
        headers={"X-CSRF-Token": csrf},
    )
    assert moderated.status_code == 200
    outsider_client = app.test_client()
    out_csrf = outsider_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    outsider_client.post(
        "/api/v1/auth/login",
        json={"email": "out@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": out_csrf},
    )
    assert outsider_client.get(
        f"/api/v1/apps/{app_one['id']}/comments?target_type=sample.comment&target_id=t1"
    ).status_code == 403
    deleted = client.delete(
        f"/api/v1/apps/{app_one['id']}/comments/{comment['id']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert deleted.status_code == 200
    assert app.test_client().get(
        f"/api/v1/apps/{app_one['id']}/comments?target_type=sample.comment&target_id=t1"
    ).status_code == 401
    registry.set_active_checker(lambda key: False)
    assert client.get(
        f"/api/v1/apps/{app_one['id']}/comments?target_type=sample.comment&target_id=t1"
    ).status_code == 422


def test_comments_panel_escapes_content_and_renders_threads(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    from flask import render_template_string

    owner, member, outsider, app_one, file, registry = _setup(app, client, csrf, db)
    created = client.post(
        f"/api/v1/apps/{app_one['id']}/comments",
        json={
            "target_type": "sample.comment",
            "target_id": "t1",
            "body": "<script>alert(1)</script>",
            "attachment_ids": [file["id"]],
        },
        headers={"X-CSRF-Token": csrf},
    )
    comment = created.get_json()["data"]["comment"]
    reply = client.post(
        f"/api/v1/apps/{app_one['id']}/comments",
        json={"target_type": "sample.comment", "target_id": "t1", "body": "Reply", "parent_id": comment["id"]},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["comment"]
    with app.test_request_context("/"):
        from polyglav_hub.auth import create_session

        from polyglav_hub.db import connect

        connection = connect(app.config["DATABASE"])
        try:
            _session, token = create_session(db, owner["id"])
        finally:
            connection.close()
        html = render_template_string(
            '{% from "components/comments_panel.html" import comments_panel %}'
            "{{ comments_panel(app_id, comments, 'sample.comment', 't1', True, True) }}",
            app_id=app_one["id"],
            comments=[comment, reply],
        )
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>alert(1)</script>" not in html
    assert "file.txt" in html
    assert "comment-reply" in html
    assert "Reply" in html
    assert "Resolve" in html or "Reopen" in html
