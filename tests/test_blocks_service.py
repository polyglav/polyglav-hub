from __future__ import annotations

from pathlib import Path

import pytest

from polyglav_hub.app import create_app
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.files import store_file
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.context import ExtensionContext
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
import polyglav_blocks
from polyglav_blocks import services as blocks

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _app(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    data = tmp_path / "data"
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "test-secret",
        "DATA_DIR": str(data),
        "DATABASE": str(data / "hub.sqlite3"),
        "LOG_LEVEL": "CRITICAL",
    })
    connection = __import__("sqlite3").connect(app.config["DATABASE"])
    connection.row_factory = __import__("sqlite3").Row
    from polyglav_hub.migrations import apply_migrations
    apply_migrations(connection)
    assert sync_catalog(
        connection,
        [str(FIXTURE_PACKAGES), str(Path(polyglav_blocks.__file__).parent)],
        kernel_version="0.6.0",
    )["errors"] == []
    with app.app_context():
        load_extensions(app)
    with transaction(connection):
        owner = create_user(connection, "owner@example.com", "Owner", "a long password")
        app_row = install_from_catalog(connection, owner["id"], "sample-app")
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    containers = {}
    def exists(conn, app_id, container_id):
        return app_id in containers or app_row["id"] == app_id
    def can_access(conn, app_id, container_id, user_id):
        return True
    def changed(conn, app_id, container_id):
        containers.setdefault(app_id, 0)
        containers[app_id] += 1
    ExtensionContext(registry, "test").add_block_container({
        "key": "test.container", "exists": exists, "can_access": can_access,
        "on_blocks_changed": changed,
    })
    return app, connection, owner, app_row, containers


def test_blocks_create_validate_reorder_and_task_state(tmp_path: Path, monkeypatch) -> None:
    app, db, owner, app_row, containers = _app(tmp_path, monkeypatch)
    with app.app_context(), transaction(db):
        heading = blocks.create_block(
            db, app_row["id"], "test.container", "doc-1", owner["id"], "heading",
            "Title", properties={"level": 2},
        )
        task = blocks.create_block(
            db, app_row["id"], "test.container", "doc-1", owner["id"], "task",
            "Do it", properties={"checked": False},
        )
    assert app is not None and owner["id"]
    assert heading["properties"]["level"] == 2
    with app.app_context():
        assert list(blocks.block_types())[0]["key"] == "heading"
        assert [item["id"] for item in blocks.list_blocks(
            db, app_row["id"], "test.container", "doc-1", actor_id=owner["id"]
        )] == [heading["id"], task["id"]]
        with pytest.raises(ApiError) as error:
            blocks.validate_properties(db, app_row["id"], "heading", {"level": 9})
        assert error.value.status == 422
        with transaction(db):
            reordered = blocks.reorder_blocks(
                db, app_row["id"], "test.container", "doc-1", [task["id"], heading["id"]], owner["id"]
            )
            checked = blocks.set_task_state(db, app_row["id"], task["id"], True)
    assert [item["id"] for item in reordered] == [task["id"], heading["id"]]
    assert checked["properties"]["checked"] is True
    assert containers[app_row["id"]] >= 4


def test_blocks_validate_files_and_unknown_types(tmp_path: Path, monkeypatch) -> None:
    app, db, owner, app_row, _containers = _app(tmp_path, monkeypatch)
    with app.app_context():
        with pytest.raises(ApiError) as unknown:
            blocks.create_block(
                db, app_row["id"], "test.container", "doc-1", owner["id"], "unknown"
            )
        assert unknown.value.status == 422
        with transaction(db):
            stored = store_file(
                db, app_row["id"], owner["id"], "image.png", "image/png", b"png",
                data_dir=app.config["DATA_DIR"], max_bytes=100,
            )
            image = blocks.create_block(
                db, app_row["id"], "test.container", "doc-1", owner["id"], "image", "",
                properties={"file_id": stored["id"]},
            )
        assert image["properties"]["file_id"] == stored["id"]
        with pytest.raises(ApiError):
            blocks.create_block(
                db, app_row["id"], "test.container", "doc-1", owner["id"], "file", "",
                properties={"file_id": "missing"},
            )
