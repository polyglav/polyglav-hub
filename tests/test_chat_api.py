from __future__ import annotations

import json
import time
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_chat import MANIFEST, runtime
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
    result = sync_catalog(
        db,
        [str(Path(MANIFEST).parent), str(app_root)],
        kernel_version=__version__,
    )
    assert result["errors"] == []
    with app.app_context():
        load_extensions(app)
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password", is_admin=True)
        app_row = install_from_catalog(db, owner["id"], "chat-sample")
    return owner, app_row


def _client_for(app: Flask, email: str) -> tuple[FlaskClient, str]:
    client = app.test_client()
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "a long password"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    return client, csrf


def test_assistant_scope_validation_and_streaming_turn(app: Flask, db, tmp_path, monkeypatch) -> None:
    owner, app_row = _setup(app, db, tmp_path, monkeypatch)
    client, csrf = _client_for(app, "owner@example.com")

    def fake_runner(record, prompt, profile, context):
        yield {"type": "token", "text": f"{record.scope}:{prompt}"}
        yield {"type": "turn.finished", "status": "done"}

    runtime.set_runner_factory(fake_runner)
    try:
        bad = client.post(
            "/api/v1/chat/assistant/turns",
            json={"prompt": "hi", "scope": "nope"},
            headers={"X-CSRF-Token": csrf},
        )
        assert bad.status_code == 422
        missing_app = client.post(
            "/api/v1/chat/assistant/turns",
            json={"prompt": "hi", "scope": "app"},
            headers={"X-CSRF-Token": csrf},
        )
        assert missing_app.status_code == 422
        started = client.post(
            "/api/v1/chat/assistant/turns",
            json={"prompt": "hello", "scope": "app", "app_id": app_row["id"]},
            headers={"X-CSRF-Token": csrf},
        )
        assert started.status_code == 202
        turn_id = started.get_json()["data"]["turn"]["id"]
        deadline = time.time() + 3
        state = None
        while time.time() < deadline:
            state = client.get(f"/api/v1/chat/assistant/turns/{turn_id}").get_json()["data"]["turn"]
            if state["closed"]:
                break
            time.sleep(0.02)
        assert state and state["content"] == "app:hello"
        events = client.get(f"/api/v1/chat/assistant/turns/{turn_id}/events").get_data(as_text=True)
        assert "event: token" in events and "app:hello" in events
        web = client.post(
            "/api/v1/chat/assistant/turns",
            json={"prompt": "hello", "scope": "web"},
            headers={"X-CSRF-Token": csrf},
        )
        assert web.status_code == 202
        tools = client.get("/api/v1/chat/tools?scope=web").get_json()["data"]["tools"]
        assert tools == []
        none_turn = client.post(
            "/api/v1/chat/assistant/turns",
            json={"prompt": "hello", "scope": "none"},
            headers={"X-CSRF-Token": csrf},
        )
        assert none_turn.status_code == 202
        none_id = none_turn.get_json()["data"]["turn"]["id"]
        deadline = time.time() + 3
        none_state = None
        while time.time() < deadline:
            none_state = client.get(f"/api/v1/chat/assistant/turns/{none_id}").get_json()["data"]["turn"]
            if none_state["closed"]:
                break
            time.sleep(0.02)
        assert none_state and none_state["content"] == "none:hello"
        none_tools = client.get("/api/v1/chat/tools?scope=none").get_json()["data"]["tools"]
        assert none_tools == []
    finally:
        runtime.set_runner_factory(None)


def test_app_chat_sessions_profile_and_permissions(app: Flask, db, tmp_path, monkeypatch) -> None:
    owner, app_row = _setup(app, db, tmp_path, monkeypatch)
    other_client, other_csrf = _client_for(app, "owner@example.com")
    with transaction(db):
        outsider = create_user(db, "outsider@example.com", "Outsider", "a long password")
    out_client, out_csrf = _client_for(app, "outsider@example.com")
    base = f"/api/v1/apps/{app_row['id']}/chat"
    assert out_client.get(base + "/sessions").status_code == 403
    created = other_client.post(
        base + "/sessions",
        json={"title": "First"},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert created.status_code == 201
    session = created.get_json()["data"]["session"]
    listed = other_client.get(base + "/sessions").get_json()["data"]["sessions"]
    assert [item["id"] for item in listed] == [session["id"]]
    profile = other_client.get(base + "/profile").get_json()["data"]["profile"]
    assert profile["mode"] == "read" and profile["api_key_configured"] is False
    updated = other_client.patch(
        base + "/profile",
        json={"provider": "openai", "model": "test-model", "mode": "write", "web_search": True},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert updated.status_code == 200
    secret = other_client.put(
        base + "/profile/secret",
        json={"provider": "openai", "api_key": "super-secret-value"},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert secret.status_code == 200
    assert "super-secret-value" not in secret.get_data(as_text=True)
    configured = other_client.get(base + "/profile").get_json()["data"]["profile"]
    assert configured["api_key_configured"] is True
    assert "super-secret-value" not in json.dumps(configured)

    def fake_runner(record, prompt, profile, context):
        yield {"type": "token", "text": "answer"}
        yield {"type": "turn.finished", "status": "done"}

    runtime.set_runner_factory(fake_runner)
    try:
        started = other_client.post(
            base + f"/sessions/{session['id']}/turns",
            json={"prompt": "question"},
            headers={"X-CSRF-Token": other_csrf},
        )
        assert started.status_code == 202
        turn_id = started.get_json()["data"]["turn"]["id"]
        deadline = time.time() + 3
        turns = []
        while time.time() < deadline:
            turns = other_client.get(base + f"/sessions/{session['id']}").get_json()["data"]["turns"]
            if turns and turns[0]["status"] == "done":
                break
            time.sleep(0.02)
        assert turns and turns[0]["content"] == "answer"
        export = other_client.get(base + f"/sessions/{session['id']}/export?format=md")
        assert export.status_code == 200 and "answer" in export.get_data(as_text=True)
        renamed = other_client.patch(
            base + f"/sessions/{session['id']}",
            json={"title": "Renamed"},
            headers={"X-CSRF-Token": other_csrf},
        )
        assert renamed.get_json()["data"]["session"]["title"] == "Renamed"
        deleted = other_client.delete(
            base + f"/sessions/{session['id']}", headers={"X-CSRF-Token": other_csrf}
        )
        assert deleted.status_code == 200
        assert other_client.get(base + "/sessions").get_json()["data"]["sessions"] == []
        restored = other_client.post(
            base + f"/sessions/{session['id']}/restore", headers={"X-CSRF-Token": other_csrf}
        )
        assert restored.status_code == 200
        assert len(other_client.get(base + "/sessions").get_json()["data"]["sessions"]) == 1
        assert out_client.get(base + "/sessions").status_code == 403
    finally:
        runtime.set_runner_factory(None)
