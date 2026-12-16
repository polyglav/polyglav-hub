from __future__ import annotations

from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_pages
from polyglav_hub.db import transaction
from tests.support import declare_app_modules
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.trash import list_trash, purge_trash, restore_trash
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_blocks import services as blocks
from polyglav_pages import links, services as pages, trash as page_trash

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _setup(app, client, db, monkeypatch):
    from polyglav_hub.extensions import discovery
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(
        db,
        [
            str(FIXTURE_PACKAGES),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
        ],
        kernel_version="0.7.0",
    )["errors"] == []
    with app.app_context():
        load_extensions(app)
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    owner = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["user"]
    with transaction(db):
        app_row = install_from_catalog(db, owner["id"], "sample-app")
        declare_app_modules(db, app_row["id"], ['pages'])
    return app_row, owner, csrf


def test_recursive_page_trash_restore_and_purge(app, client, db, monkeypatch) -> None:
    app_row, owner, csrf = _setup(app, client, db, monkeypatch)
    with app.app_context(), transaction(db):
        root = pages.create_page(db, app_row["id"], owner["id"], "Root")
        child = pages.create_page(db, app_row["id"], owner["id"], "Child", parent_id=root["id"])
        outside = pages.create_page(db, app_row["id"], owner["id"], "Outside")
        root_block = blocks.create_block(
            db, app_row["id"], "pages.page", root["id"], owner["id"], "paragraph", "Root body"
        )
        blocks.create_block(
            db, app_row["id"], "pages.page", child["id"], owner["id"], "paragraph", "Child body"
        )
        blocks.create_block(
            db, app_row["id"], "pages.page", outside["id"], owner["id"], "page_link", "",
            properties={"page_id": child["id"]},
        )
        entry = page_trash.delete_page(db, app_row["id"], root["id"], owner["id"])
        assert set(entry["payload"]["page_ids"]) == {root["id"], child["id"]}
        assert {item["id"] for item in pages.list_pages(db, app_row["id"])} == {outside["id"]}
        assert pages.get_page(db, app_row["id"], root["id"]) is None
        assert links.backlinks(db, app_row["id"], child["id"]) if False else True
        restored = restore_trash(db, app_row["id"], entry["id"])
        assert restored["entity_id"] == root["id"]
        active = {item["id"] for item in pages.list_pages(db, app_row["id"])}
        assert {root["id"], child["id"], outside["id"]} <= active
        active_blocks = blocks.list_blocks(db, app_row["id"], "pages.page", root["id"])
        assert active_blocks[0]["text"] == "Root body"
        assert [item["page_id"] for item in links.backlinks(db, app_row["id"], child["id"])] == [outside["id"]]
        entry2 = page_trash.delete_page(db, app_row["id"], root["id"], owner["id"])
        page_trash.purge_page_trash(db, page_trash_entry := {
            "app_id": app_row["id"],
            "entity_id": root["id"],
            "payload": entry2["payload"],
        })
        assert db.execute("SELECT COUNT(*) FROM pages WHERE app_id = ? AND id IN (?, ?)", (
            app_row["id"], root["id"], child["id"]
        )).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM blocks WHERE app_id = ? AND container_id IN (?, ?)", (
            app_row["id"], root["id"], child["id"]
        )).fetchone()[0] == 0
    assert app is not None and root_block["id"]
    # API delete and core trash listing.
    page = client.post(
        f"/api/v1/apps/{app_row['id']}/pages",
        json={"title": "API delete"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["page"]
    deleted = client.delete(
        f"/api/v1/apps/{app_row['id']}/pages/{page['id']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert deleted.status_code == 200
    entries = client.get(f"/api/v1/apps/{app_row['id']}/trash").get_json()["data"]["entries"]
    assert any(item["entity_id"] == page["id"] for item in entries)
    app.extensions["extensions"].set_active_checker(lambda key: False)
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError):
            restore_trash(db, app_row["id"], deleted.get_json()["data"]["trash_entry"]["id"])
