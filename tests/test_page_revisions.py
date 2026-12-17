from __future__ import annotations

from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_pages
from polyglav_hub.db import transaction
from tests.support import declare_app_modules
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.revisions import restore_revision
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_blocks import services as blocks
from polyglav_pages import links, revisions, services as pages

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
        kernel_version="0.8.0",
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


def test_page_revision_snapshot_coalescing_and_restore(app, client, db, monkeypatch) -> None:
    app_row, owner, csrf = _setup(app, client, db, monkeypatch)
    base = f"/api/v1/apps/{app_row['id']}"
    with app.app_context():
        with transaction(db):
            page = pages.create_page(db, app_row["id"], owner["id"], "Original")
            target = pages.create_page(db, app_row["id"], owner["id"], "Target")
            block = blocks.create_block(
                db, app_row["id"], "pages.page", page["id"], owner["id"], "paragraph", "First"
            )
            blocks.create_block(
                db, app_row["id"], "pages.page", page["id"], owner["id"], "page_link", "",
                properties={"page_id": target["id"]},
            )
            first = revisions.snapshot_page(db, app_row["id"], page["id"], owner["id"], "save", coalesce=False)
            assert first["data"]["page"]["title"] == "Original"
            assert first["data"]["blocks"][0]["text"] == "First"
            assert first["data"]["links"][0]["page_id"] == target["id"]
            # Coalesced save updates the latest revision instead of adding one.
            pages.update_page(db, app_row["id"], page["id"], title="Changed")
            coalesced = revisions.snapshot_page(db, app_row["id"], page["id"], owner["id"], "save")
            assert coalesced["id"] == first["id"]
            assert coalesced["data"]["page"]["title"] == "Changed"
            assert len(revisions.history(db, app_row["id"], page["id"])) == 1
            blocks.delete_block(db, app_row["id"], block["id"], owner["id"])
            restored = restore_revision(db, app_row["id"], first["id"], actor_id=owner["id"])
            assert restored["restored"] is True
            assert pages.require_page(db, app_row["id"], page["id"])["title"] == "Changed"
            active = blocks.list_blocks(db, app_row["id"], "pages.page", page["id"])
            assert [item["text"] for item in active] == ["First", ""]
            assert links.backlinks(db, app_row["id"], target["id"])[0]["page_id"] == page["id"]
            history = revisions.history(db, app_row["id"], page["id"])
            assert len(history) == 2
            assert history[0]["reason"] == "before restore"
    assert app is not None
    # API snapshot and history endpoints.
    created = client.post(base + "/pages", json={"title": "API page"}, headers={"X-CSRF-Token": csrf})
    page_id = created.get_json()["data"]["page"]["id"]
    snap = client.post(base + f"/pages/{page_id}/snapshot", json={}, headers={"X-CSRF-Token": csrf})
    assert snap.status_code == 201
    history = client.get(base + f"/pages/{page_id}/history")
    assert history.status_code == 200
    assert history.get_json()["data"]["revisions"][0]["target_type"] == "pages.page"
    app.extensions["extensions"].set_active_checker(lambda key: False)
    with pytest.raises(ApiError):
        with app.app_context(), transaction(db):
            restore_revision(db, app_row["id"], first["id"], actor_id=owner["id"])
