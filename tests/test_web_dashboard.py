from __future__ import annotations

import re
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.access_requests import request_app_access
from polyglav_hub.domain.apps import install_app


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _register_web(client: FlaskClient, email: str = "owner@example.com") -> None:
    page = client.get("/register")
    token = _csrf(page.get_data(as_text=True))
    response = client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner",
            "email": email,
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )
    assert response.status_code == 302


def test_home_and_edit_layout_flow(client: FlaskClient, db) -> None:
    assert client.get("/home").status_code == 302
    _register_web(client)
    home = client.get("/home")
    assert home.status_code == 200
    html = home.get_data(as_text=True)
    assert "Continue" in html
    assert "Needs attention" in html
    assert "Account" in html
    assert 'href="/home/edit"' in html
    assert 'href="/apps/catalog"' in html
    assert 'class="icon-button is-active" href="/home"' in html
    edit = client.get("/home/edit")
    assert edit.status_code == 200
    edit_html = edit.get_data(as_text=True)
    assert 'name="enabled-continue"' in edit_html
    assert 'name="span-continue"' in edit_html
    assert 'name="enabled-notifications"' in edit_html
    assert 'name="enabled-comments"' in edit_html
    assert "style=" not in edit_html
    token = _csrf(edit_html)
    saved = client.post(
        "/home/edit",
        data={
            "_csrf": token,
            "enabled-account": "1",
            "enabled-continue": "1",
            "order-account": "2",
            "span-account": "4",
            "order-continue": "1",
            "span-continue": "12",
            "order-access_requests": "3",
            "span-access_requests": "6",
        },
    )
    assert saved.status_code == 302
    updated = client.get("/home").get_data(as_text=True)
    assert 'data-widget="continue"' in updated
    assert 'data-widget="account"' in updated
    assert 'data-widget="access_requests"' not in updated
    assert 'data-widget="notifications"' not in updated
    assert 'data-widget="comments"' not in updated
    edit_again = client.get("/home/edit").get_data(as_text=True)
    assert "Reset widgets" in edit_again
    token = _csrf(edit_again)
    reset = client.post("/home/edit", data={"_csrf": token, "action": "reset"})
    assert reset.status_code == 302
    restored = client.get("/home").get_data(as_text=True)
    assert 'data-widget="access_requests"' in restored
    assert 'data-widget="notifications"' in restored
    assert 'data-widget="comments"' in restored


def test_home_shows_scoped_real_data_and_escapes_content(
    app: Flask, client: FlaskClient, db
) -> None:
    _register_web(client)
    owner_id = client.get("/api/v1/me").get_json()["data"]["user"]["id"]
    with transaction(db):
        requester = db.execute("SELECT id FROM users").fetchone()["id"]
        # Create a second user directly; the owner is the only registered member.
        from polyglav_hub.domain.users import create_user

        other = create_user(db, "other@example.com", "Other", "a long password")
        installed = install_app(
            db,
            owner_id,
            {
                "key": "pages",
                "name": "<script>alert(1)</script>Pages",
                "slug": "pages",
                "join_policy": "invite_only",
            },
        )
        request_app_access(db, installed["id"], other["id"], "<b>Please</b>")
        db.execute(
            """
            INSERT INTO notifications
                (id, app_id, user_id, type, title, body, url, actor_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "notif-home-1",
                installed["id"],
                owner_id,
                "test",
                "<b>Notice</b>",
                "",
                "",
                other["id"],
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
                "comment-home-1",
                installed["id"],
                "pages.page",
                "page-1",
                "{}",
                other["id"],
                "<script>C</script>",
                "open",
                "2026-12-19T10:00:00+00:00",
                "2026-12-19T10:00:00+00:00",
            ),
        )
    home = client.get("/home").get_data(as_text=True)
    assert "&lt;script&gt;alert(1)&lt;/script&gt;Pages" in home
    assert "<script>alert(1)</script>" not in home
    assert "other@example.com" in home
    assert "&lt;b&gt;Please&lt;/b&gt;" in home
    assert "<b>Please</b>" not in home
    assert "Notifications by app" in home
    assert "Open comment threads" in home
    assert "&lt;script&gt;C&lt;/script&gt;" in home
    assert "<script>C</script>" not in home
    assert "2 unread of 2" in home
    assert f"/a/{installed['slug']}" in home
    assert requester == owner_id
