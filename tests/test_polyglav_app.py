from __future__ import annotations

from pathlib import Path

from flask import Flask

import polyglav_chat
import polyglav_polyglav_app
from polyglav_hub import __version__
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog


def _setup(app: Flask, client, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    result = sync_catalog(
        db,
        [
            str(Path(polyglav_chat.MANIFEST).parent),
            str(Path(polyglav_polyglav_app.MANIFEST).parent),
        ],
        kernel_version=__version__,
    )
    assert result["errors"] == []
    with app.app_context():
        load_extensions(app)
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password", is_admin=True)
        app_row = install_from_catalog(db, owner["id"], "polyglav")
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": csrf},
    )
    assert login.status_code == 200
    return owner, app_row, csrf


def test_polyglav_app_chat_page_sidebar_and_session_flow(app: Flask, client, db, monkeypatch) -> None:
    owner, app_row, csrf = _setup(app, client, db, monkeypatch)
    landing = client.get("/a/polyglav")
    assert landing.status_code == 200
    assert "No chats yet" in landing.get_data(as_text=True)
    chat_page = client.get("/a/polyglav/chat")
    assert chat_page.status_code == 200
    html = chat_page.get_data(as_text=True)
    assert "New chat" in html
    assert "data-chat-assistant" not in html
    assert "/a/polyglav/packages/polyglav-app/static/polyglav-app.js" in html
    created = client.post("/a/polyglav/chat/new", data={"_csrf": csrf}, follow_redirects=False)
    assert created.status_code == 302
    location = created.headers["Location"]
    assert location.startswith("/a/polyglav/chat/")
    page = client.get(location)
    assert page.status_code == 200
    assert "data-chat-composer" in page.get_data(as_text=True)
    page_html = page.get_data(as_text=True)
    assert "Search chats" in page_html
    assert "Rename session" in page_html
    assert "Export Markdown" in page_html
    assert "Delete session" in page_html
    assert 'data-session-search' in page_html
    session_id = location.rsplit("/", 1)[-1]
    renamed = client.post(
        f"/a/polyglav/chat/{session_id}/rename",
        data={"_csrf": csrf, "title": "Release planning"},
        follow_redirects=True,
    )
    assert "Release planning" in renamed.get_data(as_text=True)
    export = client.get(f"/a/polyglav/chat/{session_id}/export?format=md")
    assert export.status_code == 200 and "# Release planning" in export.get_data(as_text=True)
    deleted = client.post(
        f"/a/polyglav/chat/{session_id}/delete", data={"_csrf": csrf}, follow_redirects=True
    )
    assert "Session deleted." in deleted.get_data(as_text=True)
    restored = client.post(
        f"/a/polyglav/chat/{session_id}/restore", data={"_csrf": csrf}, follow_redirects=True
    )
    assert restored.status_code == 200
