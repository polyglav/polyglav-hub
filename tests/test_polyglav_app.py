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
    assert "Rename session" not in page_html
    assert 'data-chat-session-title' in page_html
    assert 'data-inline-title-input' in page_html
    assert 'aria-label="New chat"' in page_html
    assert "Export Markdown" in page_html
    assert "Delete session" in page_html
    assert 'data-session-search' in page_html
    assert 'class="button button-sm" href="/a/polyglav/chat/' not in page_html
    session_id = location.rsplit("/", 1)[-1]
    renamed = client.patch(
        f"/api/v1/apps/{app_row['id']}/chat/sessions/{session_id}",
        json={"title": "Release planning"},
        headers={"X-CSRF-Token": csrf},
    )
    assert renamed.status_code == 200
    renamed_page = client.get(f"/a/polyglav/chat/{session_id}").get_data(as_text=True)
    assert "Release planning" in renamed_page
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


def test_polyglav_settings_screen_saves_profile_and_secret(app: Flask, client, db, monkeypatch) -> None:
    owner, app_row, csrf = _setup(app, client, db, monkeypatch)
    page = client.get("/a/polyglav/settings")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Polyglav settings" in html
    assert 'name="provider"' in html and 'name="model"' in html
    assert "openai-compatible" in html and "anthropic" in html
    assert 'type="password"' in html
    assert 'data-agent-base-url-field' in html
    assert 'data-agent-model-field' in html
    assert 'data-agent-spinner' in html
    assert '<select class="input" id="agent-reasoning"' in html
    assert 'value="0.7"' in html and 'value="8192"' in html
    saved = client.post(
        "/a/polyglav/agent-settings",
        data={
            "_csrf": csrf,
            "provider": "openai",
            "base_url": "https://api.example.com",
            "api_key": "top-secret-key",
            "model": "gpt-test",
            "mode": "write",
            "system_prompt": "Be brief.",
            "temperature": "0.3",
            "max_tokens": "1024",
            "reasoning": "medium",
            "web_search": "1",
            "handoffs_enabled": "1",
            "handoff_permission": "ask",
            "catalog_permission": "ask",
        },
        follow_redirects=True,
    )
    assert "Polyglav settings saved." in saved.get_data(as_text=True)
    profile = client.get(f"/api/v1/apps/{app_row['id']}/chat/profile").get_json()["data"]["profile"]
    assert profile["provider"] == "openai" and profile["model"] == "gpt-test"
    assert profile["mode"] == "write" and profile["web_search"] is True
    assert profile["api_key_configured"] is True
    assert "top-secret-key" not in saved.get_data(as_text=True)
    assert "top-secret-key" not in str(profile)
    secret_file = (
        Path(app.config["DATA_DIR"])
        / "secrets"
        / "apps"
        / app_row["id"]
        / ".config"
        / "polyglav"
        / "providers.json"
    )
    assert secret_file.is_file()
    assert secret_file.stat().st_mode & 0o777 == 0o600
    page_after = client.get("/a/polyglav/settings").get_data(as_text=True)
    assert "top-secret-key" not in page_after
    assert "API key is set" in page_after
    assert 'data-agent-model-field hidden' not in page_after
    from polyglav_chat import services as chat_services

    monkeypatch.setattr(
        chat_services,
        "connect_provider",
        lambda *args, **kwargs: {
            "provider": "openai",
            "connected": True,
            "message": "connected",
            "models": ["gpt-test"],
        },
    )
    test = client.post(
        f"/api/v1/apps/{app_row['id']}/chat/profile/test",
        headers={"X-CSRF-Token": csrf},
    )
    assert test.status_code == 200
    assert test.get_json()["data"]["result"]["connected"] is True
    assert test.get_json()["data"]["result"]["models"] == ["gpt-test"]


def test_polyglav_archive_excludes_sessions_and_secrets_and_uninstall_cleans(
    app: Flask, client, db, monkeypatch
) -> None:
    import io
    import zipfile

    from polyglav_chat import MANIFEST as CHAT_MANIFEST
    from polyglav_chat import portability as chat_portability
    from polyglav_chat import services as chat_services
    from polyglav_hub.domain.portability import export_app_archive
    from polyglav_hub.domain.uninstall import uninstall_app

    owner, app_row, csrf = _setup(app, client, db, monkeypatch)
    movie = client.post(
        "/a/polyglav/chat/new", data={"_csrf": csrf}, follow_redirects=False
    )
    session_id = movie.headers["Location"].rsplit("/", 1)[-1]
    with transaction(db):
        chat_services.update_profile(
            db, app_row["id"], {"provider": "openai", "model": "test-model"}
        )
    chat_services.set_secret(app.config["DATA_DIR"], app_row["id"], "openai", "archive-secret")
    with transaction(db):
        chat_services.create_turn(db, app_row["id"], owner["id"], session_id, "private prompt text")
    with app.app_context():
        archive_bytes = export_app_archive(db, app_row["id"], data_dir=app.config["DATA_DIR"])
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            assert "manifest.json" in archive.namelist()
            data_text = archive.read("data.json").decode("utf-8")
        assert "private prompt text" not in data_text
        assert "archive-secret" not in data_text
        assert session_id not in data_text
        assert "test-model" in data_text
        handler = chat_portability.export_handler()
        exported = handler["export"](db, app_row["id"])
        assert exported["profiles"][0]["model"] == "test-model"
        assert "api_key" not in str(exported)
        with transaction(db):
            handler["import_"](db, app_row["id"], {"profiles": exported["profiles"]}, {})
            imported = db.execute(
                "SELECT model FROM chat_agent_profiles WHERE app_id = ?", (app_row["id"],)
            ).fetchone()
            assert imported["model"] == "test-model"
        workspace = Path(app.config["DATA_DIR"]) / "agents" / app_row["id"]
        workspace.mkdir(parents=True, exist_ok=True)
        (workspace / "note.txt").write_text("agent workspace")
        with transaction(db):
            uninstall_app(
                db,
                app_row["id"],
                owner["id"],
                confirm_slug="polyglav",
                archive_confirmed=True,
            )
    assert not (Path(app.config["DATA_DIR"]) / "secrets" / "apps" / app_row["id"]).exists()
    assert not workspace.exists()
    assert db.execute("SELECT COUNT(*) FROM chat_sessions WHERE app_id = ?", (app_row["id"],)).fetchone()[0] == 0
