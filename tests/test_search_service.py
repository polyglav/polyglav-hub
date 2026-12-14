from __future__ import annotations

from pathlib import Path

import pytest
from flask import Flask

from polyglav_hub import cli
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import disable_app, enable_app, install_app, update_app
from polyglav_hub.domain.search import (
    accessible_app_ids,
    index_document,
    reindex_app,
    search_documents,
)
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions.context import ExtensionContext


def _setup(db):
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        outsider = create_user(db, "out@example.com", "Out", "a long password")
        app_one = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages", "description": "Team notes"})
        app_two = install_app(db, outsider["id"], {"key": "databases", "name": "Databases", "slug": "databases", "description": "Private notes"})
    return owner, outsider, app_one, app_two


def test_search_access_visibility_disabled_and_app_metadata(app: Flask, db) -> None:
    owner, outsider, app_one, app_two = _setup(db)
    results = search_documents(db, "notes", user_id=owner["id"])
    assert [item["app_id"] for item in results] == [app_one["id"]]
    assert search_documents(db, "notes", user_id=owner["id"], app_id=app_two["id"]) == []
    with transaction(db):
        index_document(db, app_one["id"], "custom", "c1", "Runbook", "restart local notes service", "/a/pages/runbook")
    results = search_documents(db, "restart OR notes", user_id=owner["id"])
    assert results[0]["source_id"] == "c1"
    assert "restart" in results[0]["snippet"]
    assert search_documents(db, "restart", user_id=outsider["id"], app_id=app_one["id"]) == []
    with transaction(db):
        update_app(db, app_one["id"], description="Updated searchable phrase", actor_id=owner["id"])
    assert search_documents(db, "Updated searchable", user_id=owner["id"])[0]["app_id"] == app_one["id"]
    with transaction(db):
        db.execute(
            "INSERT INTO app_visibility (app_id, user_id, visible, updated_at) VALUES (?, ?, 0, 'now')",
            (app_one["id"], owner["id"]),
        )
    assert accessible_app_ids(db, owner["id"]) == set()
    assert search_documents(db, "Updated searchable", user_id=owner["id"]) == []
    with transaction(db):
        db.execute("DELETE FROM app_visibility")
        disable_app(db, app_one["id"], owner["id"])
    assert search_documents(db, "Updated searchable", user_id=owner["id"]) == []
    with transaction(db):
        enable_app(db, app_one["id"], owner["id"])
    assert search_documents(db, "Updated searchable", user_id=owner["id"])[0]["app_id"] == app_one["id"]


def test_reindex_and_active_extension_indexers(app: Flask, db) -> None:
    owner, outsider, app_one, app_two = _setup(db)
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    ExtensionContext(registry, "test-package").add_search_indexer(
        {
            "key": "test.indexer",
            "collect": lambda connection, app_id: [
                {
                    "source_type": "page",
                    "source_id": "p1",
                    "title": "Extension page",
                    "body": "Unique extension body",
                    "url": "/a/pages/p1",
                }
            ],
        }
    )
    with app.app_context(), transaction(db):
        index_document(db, app_one["id"], "custom", "stale", "Stale", "old content", "/stale")
        count = reindex_app(db, app_one["id"])
        assert count == 2
        results = search_documents(db, "Unique extension", user_id=owner["id"])
        assert [item["source_id"] for item in results] == ["p1"]
        # Reindex clears stale docs.
        assert search_documents(db, "stale", user_id=owner["id"]) == []
    registry.set_active_checker(lambda key: False)
    with app.app_context(), transaction(db):
        assert reindex_app(db, app_one["id"]) == 1
        assert search_documents(db, "Unique extension", user_id=owner["id"]) == []


def test_cli_reindex(tmp_path: Path, monkeypatch, capsys, app: Flask, db) -> None:
    _owner, _outsider, app_one, _app_two = _setup(db)
    config = tmp_path / "config.toml"
    config.write_text(
        f'data_dir = "{app.config["DATA_DIR"]}"\ndatabase = "{app.config["DATABASE"]}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("POLYGLAV_HUB_CONFIG", str(config))
    assert cli.main(["search", "reindex"]) == 0
    output = capsys.readouterr().out
    assert "pages: 1 document(s)" in output
    assert "databases: 1 document(s)" in output
    assert cli.main(["search", "reindex", "--app", app_one["id"]]) == 0
    assert "pages: 1 document(s)" in capsys.readouterr().out
