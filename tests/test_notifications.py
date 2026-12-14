from __future__ import annotations

import pytest
from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.notifications import (
    create_notification,
    list_notifications,
    mark_all_read,
    mark_read,
    unread_count,
)
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.context import ExtensionContext


def test_notification_dedupe_self_and_delivery_channels(app: Flask, db) -> None:
    with transaction(db):
        actor = create_user(db, "actor@example.com", "Actor", "a long password")
        target = create_user(db, "target@example.com", "Target", "a long password")
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    delivered = []
    ExtensionContext(registry, "test-package").add_notification_channel(
        {"key": "test.channel", "send": lambda record: delivered.append(record)}
    )
    with app.app_context(), transaction(db):
        assert create_notification(db, actor["id"], "x", "Self", actor_id=actor["id"]) is None
        first = create_notification(
            db,
            target["id"],
            "comment.reply",
            "Reply",
            body="Hello",
            app_id=None,
            actor_id=actor["id"],
            entity_type="comment",
            entity_id="c1",
        )
        assert first is not None
        assert delivered and delivered[0]["id"] == first["id"]
        duplicate = create_notification(
            db,
            target["id"],
            "comment.reply",
            "Reply",
            actor_id=actor["id"],
            entity_type="comment",
            entity_id="c1",
        )
        assert duplicate is None
        different = create_notification(
            db,
            target["id"],
            "comment.mention",
            "Mention",
            actor_id=actor["id"],
            entity_type="comment",
            entity_id="c1",
        )
        assert different is not None
        assert unread_count(db, target["id"]) == 2
        assert [item["id"] for item in list_notifications(db, target["id"])] == [different["id"], first["id"]]
        marked = mark_read(db, first["id"], target["id"])
        assert marked["read_at"]
        with pytest.raises(ApiError) as error:
            mark_read(db, first["id"], actor["id"])
        assert error.value.status == 404
        changed = mark_all_read(db, target["id"])
        assert changed == 1
        assert unread_count(db, target["id"]) == 0
        assert list_notifications(db, target["id"], unread_only=True) == []
    registry.set_active_checker(lambda key: False)
    with app.app_context(), transaction(db):
        created = create_notification(db, target["id"], "inactive", "No channel", actor_id=actor["id"])
        assert created is not None
    assert len(delivered) == 2


def test_notification_api_pagination_and_isolation(
    app: Flask, client: FlaskClient, csrf: str, db
) -> None:
    assert client.get("/api/v1/notifications").status_code == 401
    first = client.post(
        "/api/v1/auth/register",
        json={"email": "one@example.com", "password": "a long password", "display_name": "One"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["user"]
    with transaction(db):
        actor = create_user(db, "actor@example.com", "Actor", "a long password")
        other = create_user(db, "other@example.com", "Other", "a long password")
        for index in range(3):
            create_notification(
                db,
                first["id"],
                "test",
                f"Notice {index}",
                actor_id=actor["id"],
                entity_id=str(index),
                dedupe_window=0,
            )
        create_notification(
            db, other["id"], "test", "Other notice", actor_id=actor["id"], dedupe_window=0
        )
    response = client.get("/api/v1/notifications?limit=2&offset=1")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert len(data["notifications"]) == 2
    assert data["total"] == 3
    assert data["limit"] == 2 and data["offset"] == 1
    assert all(item["user_id"] == first["id"] for item in data["notifications"])
    unread = client.get("/api/v1/notifications?unread=1")
    assert len(unread.get_json()["data"]["notifications"]) == 3
    assert client.get("/api/v1/notifications?limit=bad").status_code == 422
    notice_id = data["notifications"][0]["id"]
    marked = client.post(
        f"/api/v1/notifications/{notice_id}/read", headers={"X-CSRF-Token": csrf}
    )
    assert marked.status_code == 200
    assert marked.get_json()["data"]["notification"]["read_at"]
    assert client.post(
        "/api/v1/notifications/read-all", json={}, headers={"X-CSRF-Token": csrf}
    ).get_json()["data"]["updated"] == 2
    assert client.get("/api/v1/notifications/unread-count").get_json()["data"]["unread_count"] == 0
    other_client = app.test_client()
    other_csrf = other_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    other_client.post(
        "/api/v1/auth/login",
        json={"email": "other@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert other_client.post(
        f"/api/v1/notifications/{notice_id}/read",
        headers={"X-CSRF-Token": other_csrf},
    ).status_code == 404
    assert len(other_client.get("/api/v1/notifications").get_json()["data"]["notifications"]) == 1
