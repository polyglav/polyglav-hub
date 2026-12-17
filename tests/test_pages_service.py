from __future__ import annotations

from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_pages
from polyglav_hub.app import create_app
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_pages import services as pages
from polyglav_hub.migrations import apply_migrations

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _setup(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    data = tmp_path / "data"
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test",
            "DATA_DIR": str(data),
            "DATABASE": str(data / "hub.sqlite3"),
            "LOG_LEVEL": "CRITICAL",
        }
    )
    import sqlite3
    connection = sqlite3.connect(app.config["DATABASE"])
    connection.row_factory = sqlite3.Row
    apply_migrations(connection)
    result = sync_catalog(
        connection,
        [
            str(FIXTURE_PACKAGES),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
        ],
        kernel_version="0.8.0",
    )
    assert result["errors"] == []
    with app.app_context():
        load_extensions(app)
    with transaction(connection):
        owner = create_user(connection, "owner@example.com", "Owner", "a long password")
        app_row = install_from_catalog(connection, owner["id"], "sample-app")
    return app, connection, owner, app_row


def test_page_kinds_schema_and_tree_operations(tmp_path: Path, monkeypatch) -> None:
    app, db, owner, app_row = _setup(tmp_path, monkeypatch)
    with transaction(db):
        default = pages.ensure_kind(db, app_row["id"])
        assert default["key"] == "document"
        proposal = pages.create_kind(
            db,
            app_row["id"],
            "proposal",
            "Proposal",
            {
                "fields": [
                    {"key": "status", "type": "string", "required": True, "label": "Status"}
                ]
            },
        )
        assert proposal["schema"]["fields"][0]["key"] == "status"
        with pytest.raises(ApiError) as missing:
            pages.create_page(
                db, app_row["id"], owner["id"], "Untitled", kind="proposal"
            )
        assert missing.value.status == 422
        root = pages.create_page(
            db,
            app_row["id"],
            owner["id"],
            "Root",
            kind="proposal",
            metadata={"status": "draft"},
        )
        child = pages.create_page(
            db, app_row["id"], owner["id"], "Child", parent_id=root["id"]
        )
        sibling = pages.create_page(db, app_row["id"], owner["id"], "Sibling")
        assert pages.descendants(db, app_row["id"], root["id"]) == [root["id"], child["id"]]
        moved = pages.move_page(db, app_row["id"], child["id"], sibling["id"], 1)
        assert moved["parent_id"] == sibling["id"]
        with pytest.raises(ApiError) as cycle:
            pages.move_page(db, app_row["id"], sibling["id"], child["id"])
        assert cycle.value.status == 409
        with pytest.raises(ApiError) as own_parent:
            pages.move_page(db, app_row["id"], root["id"], root["id"])
        assert own_parent.value.status == 409
        updated = pages.update_page(
            db,
            app_row["id"],
            root["id"],
            title="Renamed",
            metadata={"status": "published"},
        )
    assert updated["title"] == "Renamed"
    assert updated["metadata"]["status"] == "published"
    with app.app_context():
        assert len(pages.list_pages(db, app_row["id"])) == 3
        assert [item["key"] for item in pages.list_kinds(db, app_row["id"])] == [
            "document",
            "proposal",
        ]


def test_page_metadata_validation_and_cross_app_isolation(tmp_path: Path, monkeypatch) -> None:
    app, db, owner, app_row = _setup(tmp_path, monkeypatch)
    with transaction(db):
        pages.create_kind(
            db,
            app_row["id"],
            "budget",
            "Budget",
            {"fields": [{"key": "amount", "type": "number", "required": True}]},
        )
    with pytest.raises(ApiError) as wrong_type:
        pages.create_page(
            db, app_row["id"], owner["id"], "Budget", kind="budget", metadata={"amount": "a lot"}
        )
    assert wrong_type.value.status == 422
    with transaction(db):
        page = pages.create_page(
            db, app_row["id"], owner["id"], "Budget", kind="budget", metadata={"amount": 5}
        )
    assert page["metadata"]["amount"] == 5
    # Missing app yields not found.
    with pytest.raises(ApiError) as no_app:
        pages.list_pages(db, "missing")
    assert no_app.value.status == 404
