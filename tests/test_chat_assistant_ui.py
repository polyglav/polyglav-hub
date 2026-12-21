from __future__ import annotations

import json
from pathlib import Path

from flask import Flask

from polyglav_chat import MANIFEST
from polyglav_hub import __version__
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog


def _setup(app: Flask, db, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    app_root = tmp_path / "sample-chat-app"
    app_root.mkdir()
    (app_root / "entry.py").write_text("def register(context):\n    pass\n", encoding="utf-8")
    (app_root / "manifest.json").write_text(
        json.dumps(
            {
                "key": "sample-chat-app",
                "name": "Sample Chat App",
                "version": "1.0.0",
                "api_version": 1,
                "kernel_version": f">={__version__},<1.0",
                "entry": "entry.py:register",
                "apps": [
                    {
                        "key": "chat-sample",
                        "slug": "chat-sample",
                        "name": "Chat Sample",
                        "version": "1.0.0",
                        "description": "Sample",
                        "join_policy": "invite_only",
                        "depends_on": {"chat": ">=0.1.0"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    assert sync_catalog(
        db,
        [str(Path(MANIFEST).parent), str(app_root)],
        kernel_version=__version__,
    )["errors"] == []
    with app.app_context():
        load_extensions(app)
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password", is_admin=True)
        app_row = install_from_catalog(db, owner["id"], "chat-sample")
    return owner, app_row


def test_assistant_markup_scope_radio_and_assets(app: Flask, client, db, tmp_path, monkeypatch) -> None:
    _owner, app_row = _setup(app, db, tmp_path, monkeypatch)
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": csrf},
    )
    home = client.get("/home").get_data(as_text=True)
    assert "data-chat-assistant" in home
    assert 'role="radiogroup"' in home
    assert 'value="all"' in home and 'value="web"' in home
    assert 'value="app"' not in home
    assert '/packages/chat/static/chat.js' in home
    assert '/packages/chat/static/chat.css' in home
    app_page = client.get(f"/a/{app_row['slug']}").get_data(as_text=True)
    assert "data-chat-assistant" in app_page
    import re
    assert re.search(r'value="app"[^>]*checked', app_page)
    assert 'value="all"' in app_page and 'value="web"' in app_page
    assert "This app" in app_page and "All apps" in app_page and "Web only" in app_page
    assert 'data-assistant-open-chat' in app_page
    assert 'data-assistant-open-chat href="/apps"' in app_page
    script = client.get("/packages/chat/static/chat.js")
    assert script.status_code == 200
    js = script.get_data(as_text=True)
    assert 'await loadMessages' not in js
    assert 'root.closest(".app-shell")' in js
    css = client.get("/packages/chat/static/chat.css")
    assert css.status_code == 200
