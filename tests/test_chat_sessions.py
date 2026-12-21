from __future__ import annotations

import pytest
from flask import Flask

from pathlib import Path

from polyglav_chat import MANIFEST, portability, services
from polyglav_hub.migrations import apply_package_migrations
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError


def test_session_crud_turns_export_and_portability(app: Flask, db) -> None:
    apply_package_migrations(db, "package:chat", Path(MANIFEST).parent / "migrations")
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password", is_admin=True)
        other = create_user(db, "other@example.com", "Other", "a long password")
        app_row = install_app(db, owner["id"], {"key": "chat", "name": "Chat", "slug": "chat-app", "version": "1.0.0"})
    with transaction(db):
        session = services.create_session(db, app_row["id"], owner["id"], scope="app", context_app_id=app_row["id"])
        assert session["title"] == "New chat"
        turn = services.create_turn(db, app_row["id"], owner["id"], session["id"], "Hello there")
        services.update_turn(
            db, app_row["id"], turn["id"], content="Hi", status="done", usage={"total": 2}, cost=0.5
        )
    sessions = services.list_sessions(db, app_row["id"], owner["id"])
    assert len(sessions) == 1 and sessions[0]["title"] == "Hello there"
    assert services.list_turns(db, app_row["id"], owner["id"], session["id"])[0]["content"] == "Hi"
    assert services.list_sessions(db, app_row["id"], other["id"]) == []
    with pytest.raises(ApiError):
        services.rename_session(db, app_row["id"], other["id"], session["id"], "Nope")
    exported = services.export_session(db, app_row["id"], owner["id"], session["id"], "json")
    assert exported["session"]["id"] == session["id"]
    md = services.export_session(db, app_row["id"], owner["id"], session["id"], "md")
    assert "# Hello there" in md and "Hi" in md
    with transaction(db):
        services.rename_session(db, app_row["id"], owner["id"], session["id"], "Renamed")
        services.delete_session(db, app_row["id"], owner["id"], session["id"])
    assert services.list_sessions(db, app_row["id"], owner["id"]) == []
    with transaction(db):
        services.restore_session(db, app_row["id"], session["id"])
    assert services.list_sessions(db, app_row["id"], owner["id"])[0]["title"] == "Renamed"
    docs = portability.collect_documents(db, app_row["id"])
    assert docs and docs[0]["source_type"] == "chat.session"
    portal = portability.export_handler()
    assert portal["export"](db, app_row["id"]) == {"profiles": []}
    with transaction(db):
        portability.uninstall_handler()["cleanup"](db, app_row["id"])
    assert db.execute("SELECT COUNT(*) FROM chat_sessions WHERE app_id = ?", (app_row["id"],)).fetchone()[0] == 0
