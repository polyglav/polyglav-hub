from __future__ import annotations

import re

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.notifications import create_notification
from polyglav_hub.domain.users import create_user


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def test_notification_inbox_header_read_actions_and_isolation(
    app: Flask, client: FlaskClient, csrf: str, db
) -> None:
    assert client.get("/notifications").status_code == 302
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    )
    user = registered.get_json()["data"]["user"]
    with transaction(db):
        actor = create_user(db, "actor@example.com", "Actor", "a long password")
        app_row = install_app(db, user["id"], {"key": "pages", "name": "<b>Pages</b>", "slug": "pages"})
        with app.app_context():
            create_notification(
                db,
                user["id"],
                "comment.mention",
                "Alex mentioned you",
                body="<script>alert(1)</script>",
                url="/apps",
                app_id=app_row["id"],
                actor_id=actor["id"],
                dedupe_window=0,
            )
            create_notification(
                db,
                user["id"],
                "invitation.accepted",
                "Invitation accepted",
                actor_id=actor["id"],
                entity_id="i1",
                dedupe_window=0,
            )
    page = client.get("/notifications")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Alex mentioned you" in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;b&gt;Pages&lt;/b&gt;" in html
    assert "2 unread" in html
    assert 'action="/notifications/read-all"' in html
    assert "?filter=all" not in html
    local = client.get("/a/pages/notifications")
    assert local.status_code == 200
    local_html = local.get_data(as_text=True)
    assert "Local" in local_html and "Global" in local_html
    assert "<strong>Alex mentioned you</strong>" in local_html
    assert "<strong>Invitation accepted</strong>" not in local_html
    assert 'action="/a/pages/notifications/read-all"' in local_html
    app_global = client.get("/a/pages/notifications?scope=global").get_data(as_text=True)
    assert "<strong>Alex mentioned you</strong>" in app_global
    assert "<strong>Invitation accepted</strong>" in app_global
    home = client.get("/home").get_data(as_text=True)
    assert "notification-badge" in home
    assert "Alex mentioned you" in home
    unread = client.get("/notifications?filter=unread")
    assert unread.status_code == 200
    token = _csrf(html)
    match = re.search(r'action="/notifications/([^/]+)/read"', html)
    assert match
    marked = client.post(f"/notifications/{match.group(1)}/read", data={"_csrf": token}, follow_redirects=True)
    assert marked.status_code == 200
    assert "1 unread" in marked.get_data(as_text=True)
    page_html = client.get("/notifications").get_data(as_text=True)
    token = _csrf(page_html)
    marked_all = client.post("/notifications/read-all", data={"_csrf": token}, follow_redirects=True)
    assert marked_all.status_code == 200
    assert "All notifications marked read." in marked_all.get_data(as_text=True)
    assert "0 unread" in marked_all.get_data(as_text=True)
    assert "notification-badge" not in client.get("/home").get_data(as_text=True)
    other = app.test_client()
    other_csrf = other.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    other.post(
        "/api/v1/auth/register",
        json={"email": "out@example.com", "password": "a long password", "display_name": "Out"},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert other.get("/notifications").status_code == 200
    assert "Alex mentioned you" not in other.get("/notifications").get_data(as_text=True)
    assert "?filter=all" not in other.get("/notifications").get_data(as_text=True)
    assert other.post(
        f"/notifications/{match.group(1)}/read",
        data={"_csrf": _csrf(other.get("/notifications").get_data(as_text=True))},
    ).status_code == 404
