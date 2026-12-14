from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from flask import Flask

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.comments import (
    attach_file,
    create_comment,
    delete_comment,
    detach_file,
    edit_comment,
    list_comments,
    resolve_comment,
)
from polyglav_hub.domain.files import store_file
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.context import ExtensionContext


def _setup(app: Flask, db: sqlite3.Connection, tmp_path: Path):
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        member = create_user(db, "member@example.com", "Member", "a long password")
        outsider = create_user(db, "out@example.com", "Out", "a long password")
        app_one = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages"})
        app_two = install_app(db, owner["id"], {"key": "databases", "name": "Databases", "slug": "databases"})
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_one["id"], member["id"]),
        )
        stored = store_file(
            db,
            app_one["id"],
            owner["id"],
            "note.txt",
            "text/plain",
            b"hello",
            data_dir=app.config["DATA_DIR"],
            max_bytes=1000,
        )
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    context = ExtensionContext(registry, "test-package")
    context.add_comment_target(
        {
            "key": "sample.comment",
            "exists": lambda connection, app_id, target_id: target_id.startswith("doc-"),
            "can_access": lambda connection, app_id, target_id, user_id: user_id != outsider["id"],
            "validate_anchor": lambda connection, app_id, target_id, anchor: {
                **anchor,
                "checked": True,
            },
            "title": lambda connection, app_id, target_id: f"Title {target_id}",
            "url": lambda connection, app_id, target_id: f"/a/pages/doc/{target_id}",
        }
    )
    return owner, member, outsider, app_one, app_two, stored, registry


def test_comment_threads_mentions_replies_files_and_moderation(app: Flask, db, tmp_path: Path) -> None:
    owner, member, outsider, app_one, app_two, stored, registry = _setup(app, db, tmp_path)
    with app.app_context(), transaction(db):
        first = create_comment(
            db,
            app_one["id"],
            owner["id"],
            "sample.comment",
            "doc-1",
            "Hello @member@example.com and @out@example.com",
            anchor={"block": "b1"},
            attachment_ids=[stored["id"]],
        )
        assert first["anchor"]["checked"] is True
        assert first["author"]["email"] == "owner@example.com"
        assert [item["id"] for item in first["attachments"]] == [stored["id"]]
        assert "storage_path" not in first["attachments"][0]
        mentions = db.execute("SELECT user_id FROM comment_mentions").fetchall()
        assert [row["user_id"] for row in mentions] == [member["id"]]
        notices = db.execute("SELECT user_id, type FROM notifications").fetchall()
        assert [(row["user_id"], row["type"]) for row in notices] == [
            (member["id"], "comment.mention")
        ]
        reply = create_comment(
            db,
            app_one["id"],
            member["id"],
            "sample.comment",
            "doc-1",
            "Reply @owner@example.com",
            parent_id=first["id"],
        )
        assert reply["parent_id"] == first["id"]
        reply_notices = db.execute(
            "SELECT user_id, type FROM notifications WHERE entity_id = ?", (reply["id"],)
        ).fetchall()
        assert [(row["user_id"], row["type"]) for row in reply_notices] == [
            (owner["id"], "comment.reply")
        ]
        assert len(list_comments(db, app_one["id"], "sample.comment", "doc-1", actor_id=owner["id"])) == 2
        edited = edit_comment(db, first["id"], owner["id"], "Edited")
        assert edited["body"] == "Edited"
        with pytest.raises(ApiError) as error:
            edit_comment(db, first["id"], member["id"], "Nope")
        assert error.value.status == 403
        assert edit_comment(db, first["id"], member["id"], "Moderated", moderate=True)["body"] == "Moderated"
        resolved = resolve_comment(db, first["id"], True)
        assert resolved["status"] == "resolved"
        assert resolve_comment(db, first["id"], False)["status"] == "open"
        attached = attach_file(db, app_one["id"], reply["id"], stored["id"], member["id"])
        assert [item["id"] for item in attached["attachments"]] == [stored["id"]]
        assert detach_file(db, app_one["id"], reply["id"], stored["id"], member["id"])["attachments"] == []
        delete_comment(db, reply["id"], member["id"])
        assert len(list_comments(db, app_one["id"], "sample.comment", "doc-1", actor_id=owner["id"])) == 1
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError) as error:
            list_comments(db, app_one["id"], "sample.comment", "doc-1", actor_id=outsider["id"])
        assert error.value.status == 403
        with pytest.raises(ApiError) as error:
            list_comments(db, app_one["id"], "sample.comment", "missing", actor_id=owner["id"])
        assert error.value.status == 404
        with pytest.raises(ApiError) as error:
            list_comments(db, app_one["id"], "unknown", "doc-1", actor_id=owner["id"])
        assert error.value.status == 422
        with pytest.raises(ApiError) as error:
            create_comment(
                db, app_one["id"], owner["id"], "sample.comment", "doc-1", "x", attachment_ids=["missing"]
            )
        assert error.value.status == 404
        with pytest.raises(ApiError) as error:
            create_comment(db, app_two["id"], owner["id"], "sample.comment", "doc-1", "x", parent_id=first["id"])
        assert error.value.status == 404
    registry.set_active_checker(lambda package_key: False)
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError) as error:
            list_comments(db, app_one["id"], "sample.comment", "doc-1", actor_id=owner["id"])
        assert error.value.status == 422
    registry.set_active_checker(None)
