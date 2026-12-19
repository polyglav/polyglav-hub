from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.access_requests import request_app_access
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.dashboard import pending_access_requests, widget_content
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions.catalog import upsert_module, upsert_package
from polyglav_hub.extensions.context import ExtensionContext
from polyglav_hub.extensions.manifest import validate_package_manifest


def _register(client: FlaskClient, csrf: str, email: str = "owner@example.com") -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["user"]


def test_dashboard_layout_api_validation_and_persistence(
    app: Flask, client: FlaskClient, csrf: str, db
) -> None:
    user = _register(client, csrf)
    current = client.get("/api/v1/dashboard")
    assert current.status_code == 200
    data = current.get_json()["data"]
    assert data["customized"] is False
    assert [item["key"] for item in data["widgets"]] == [
        "continue",
        "access_requests",
        "notifications",
        "comments",
        "account",
    ]
    assert all(item["enabled"] for item in data["widgets"])
    saved = client.put(
        "/api/v1/dashboard",
        json={
            "widgets": [
                {"key": "account", "enabled": True, "span": 4},
                {"key": "continue", "enabled": True, "span": 12},
                {"key": "access_requests", "enabled": False, "span": 6},
            ]
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert saved.status_code == 200
    payload = saved.get_json()["data"]
    assert payload["customized"] is True
    assert [(item["key"], item["enabled"], item["span"]) for item in payload["widgets"]] == [
        ("account", True, 4),
        ("continue", True, 12),
        ("access_requests", False, 6),
        ("notifications", False, 6),
        ("comments", False, 6),
    ]
    for body in (
        {"widgets": "bad"},
        {"widgets": [{"key": "unknown"}]},
        {"widgets": [{"key": "continue"}, {"key": "continue"}]},
        {"widgets": [{"key": "continue", "span": 5}]},
        {"widgets": [{"key": "continue", "span": True}]},
        {"widgets": [{"key": "continue", "enabled": "yes"}]},
    ):
        response = client.put("/api/v1/dashboard", json=body, headers={"X-CSRF-Token": csrf})
        assert response.status_code == 422, body
    other = app.test_client()
    other_csrf = other.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    _register(other, other_csrf, "other@example.com")
    assert other.get("/api/v1/dashboard").get_json()["data"]["customized"] is False
    reset = client.delete("/api/v1/dashboard", headers={"X-CSRF-Token": csrf})
    assert reset.status_code == 200
    assert reset.get_json()["data"]["customized"] is False
    assert all(item["enabled"] for item in reset.get_json()["data"]["widgets"])
    actions = [
        row["action"]
        for row in db.execute("SELECT action FROM audit_log ORDER BY rowid").fetchall()
    ]
    assert actions.count("dashboard.updated") == 1
    assert actions.count("dashboard.reset") == 1
    assert user["is_admin"] is True


def test_dashboard_widget_content_is_scoped(app: Flask, db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        requester = create_user(db, "requester@example.com", "Requester", "a long password")
        app_one = install_app(
            db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages", "join_policy": "invite_only"}
        )
        request_app_access(db, app_one["id"], requester["id"], "Please")
    assert [item["app_id"] for item in pending_access_requests(db, owner["id"])] == [app_one["id"]]
    assert pending_access_requests(db, requester["id"]) == []
    apps = widget_content(db, owner, "continue")
    assert apps["kind"] == "apps"
    assert [item["id"] for item in apps["apps"]] == [app_one["id"]]
    requests = widget_content(db, owner, "access_requests")
    assert requests["requests"][0]["email"] == "requester@example.com"
    with transaction(db):
        db.execute(
            """
            INSERT INTO notifications
                (id, app_id, user_id, type, title, body, url, actor_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "notif-dashboard-1",
                app_one["id"],
                owner["id"],
                "test",
                "Notice",
                "",
                "",
                requester["id"],
                "2026-12-19T10:00:00+00:00",
            ),
        )
        db.execute(
            """
            INSERT INTO comments
                (id, app_id, target_type, target_id, anchor_json, author_id,
                 body, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "comment-dashboard-1",
                app_one["id"],
                "pages.page",
                "page-1",
                "{}",
                requester["id"],
                "Please check this",
                "open",
                "2026-12-19T10:00:00+00:00",
                "2026-12-19T10:00:00+00:00",
            ),
        )
    groups = widget_content(db, owner, "notifications")
    assert groups == {
        "kind": "notifications",
        "groups": [
            {"app_slug": "pages", "app_name": "Pages", "total": 2, "unread": 2}
        ],
    }
    threads = widget_content(db, owner, "comments")
    assert threads["kind"] == "comments"
    assert len(threads["threads"]) == 1
    thread = threads["threads"][0]
    assert thread["app_slug"] == "pages"
    assert thread["app_name"] == "Pages"
    assert thread["author"] == "Requester"
    assert thread["body"] == "Please check this"
    assert thread["title"] == "pages.page"
    assert thread["url"] == "/a/pages"
    assert widget_content(db, owner, "account")["user"]["id"] == owner["id"]


def test_active_extension_widget_is_available_and_filtered(app: Flask, db) -> None:
    manifest = validate_package_manifest(
        {
            "key": "sample-module",
            "name": "Sample",
            "version": "1.0.0",
            "api_version": 1,
            "kernel_version": ">=0.4.0,<0.11.0",
            "entry": "entry.py:register",
            "modules": [{"key": "sample", "name": "Sample", "version": "1.0.0"}],
        }
    )
    with transaction(db):
        upsert_package(db, manifest, "/tmp/sample/manifest.json")
        upsert_module(db, manifest["modules"][0])
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
    registry = app.extensions["extensions"]
    context = ExtensionContext(registry, "sample-module")
    context.add_widget(
        {
            "key": "sample.widget",
            "title": "Sample",
            "description": "From module",
            "default_span": 6,
            "render": lambda values: "<p>Sample</p>",
        }
    )
    from polyglav_hub.domain.dashboard import available_widgets, widget_content

    assert "sample.widget" in [item["key"] for item in available_widgets(db, registry=registry)]
    content = widget_content(db, owner, "sample.widget", registry=registry)
    assert content == {"kind": "extension", "html": "<p>Sample</p>"}
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 0 WHERE key = 'sample-module'")
    assert "sample.widget" not in [item["key"] for item in available_widgets(db, registry=registry)]
