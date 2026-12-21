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
    assert 'role="radio"' in home
    assert 'data-assistant-scope="all"' in home and 'data-assistant-scope="web"' in home
    assert 'data-assistant-scope="app"' not in home
    assert 'aria-checked="true"' in home
    assert 'tabindex="-1"' in home
    assert '/packages/chat/static/chat.js' in home
    assert '/packages/chat/static/chat.css' in home
    app_page = client.get(f"/a/{app_row['slug']}").get_data(as_text=True)
    assert "data-chat-assistant" in app_page
    import re
    assert re.search(r'data-assistant-scope="app"[^>]*aria-checked="true"', app_page)
    assert 'data-assistant-scope="all"' in app_page and 'data-assistant-scope="web"' in app_page
    assert "This app" in app_page and "All apps" in app_page and "Web only" in app_page
    assert 'aria-pressed="true"' in home
    assert 'data-assistant-open-chat' in app_page
    assert 'data-assistant-open-chat href="/apps"' in app_page
    script = client.get("/packages/chat/static/chat.js")
    js = script.get_data(as_text=True)
    assert 'data-icon-option-input' in js
    assert 'scopeInput?.value || "none"' in js
    assert 'data-assistant-scope' not in js
    app_js = client.get("/static/js/app.js").get_data(as_text=True)
    assert 'data-assistant-toggle' in app_js
    assert 'setAssistantOpen' in app_js
    assert 'data-icon-option-input' in app_js
    assert 'bindIconOptionGroups' in app_js
    assert 'event.target.closest("[data-chat-assistant]")' in app_js
    css = client.get("/packages/chat/static/chat.css")
    assert css.status_code == 200
    css_text = css.get_data(as_text=True)
    assert "border-radius: 14px" in css_text
    assert "bottom: calc(20px + 46px + 12px)" in css_text
    assert ".assistant-suggestions { display: grid" in css_text
    assert 'class="icon-button assistant-send"' in app_page
    assert "icon-button-primary" not in app_page
    app_css = client.get("/static/css/components.css").get_data(as_text=True)
    assert ".assistant-input-actions .assistant-send" in app_css
    assert "background: transparent" in app_css


def test_assistant_shows_on_non_chat_app_and_hides_in_polyglav_app(
    app: Flask, client, db, tmp_path, monkeypatch
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    other_root = tmp_path / "other-app"
    other_root.mkdir()
    (other_root / "entry.py").write_text("def register(context):\n    pass\n", encoding="utf-8")
    (other_root / "manifest.json").write_text(
        json.dumps(
            {
                "key": "other-app",
                "name": "Other App",
                "version": "1.0.0",
                "api_version": 1,
                "kernel_version": f">={__version__},<1.0",
                "entry": "entry.py:register",
                "apps": [
                    {
                        "key": "other",
                        "slug": "other",
                        "name": "Other",
                        "version": "1.0.0",
                        "description": "Other",
                        "join_policy": "invite_only",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    result = sync_catalog(
        db,
        [
            str(Path(MANIFEST).parent),
            str(Path(__import__("polyglav_polyglav_app").MANIFEST).parent),
            str(other_root),
        ],
        kernel_version=__version__,
    )
    assert result["errors"] == []
    with app.app_context():
        load_extensions(app)
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password", is_admin=True)
        other_app = install_from_catalog(db, owner["id"], "other")
        poly_app = install_from_catalog(db, owner["id"], "polyglav")
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    client.post(
        "/api/v1/auth/login",
        json={"email": "owner@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": csrf},
    )
    hub = client.get("/home").get_data(as_text=True)
    assert "data-chat-assistant" in hub
    assert "/packages/chat/static/chat.js" in hub
    other_page = client.get(f"/a/{other_app['slug']}").get_data(as_text=True)
    assert "data-chat-assistant" in other_page
    assert "/packages/chat/static/chat.js" in other_page
    poly_page = client.get(f"/a/{poly_app['slug']}").get_data(as_text=True)
    assert "data-chat-assistant" not in poly_page
    assert f"/a/{poly_app['slug']}" in poly_page
