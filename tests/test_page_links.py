from __future__ import annotations

from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_pages
from polyglav_hub.db import transaction
from tests.support import declare_app_modules
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_pages import links, services as pages
from polyglav_blocks import services as blocks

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
        declare_app_modules(db, app_row["id"], ['pages', 'blocks'])
    return app_row, owner, csrf


def test_page_links_derive_backlinks_and_recover_after_block_delete(app, client, db, monkeypatch) -> None:
    app_row, owner, csrf = _setup(app, client, db, monkeypatch)
    with app.app_context(), transaction(db):
        source = pages.create_page(db, app_row["id"], owner["id"], "Source")
        target = pages.create_page(db, app_row["id"], owner["id"], "Target")
        link = blocks.create_block(
            db,
            app_row["id"],
            "pages.page",
            source["id"],
            owner["id"],
            "page_link",
            "",
            properties={"page_id": target["id"]},
        )
        assert [item["page_id"] for item in links.backlinks(db, app_row["id"], target["id"])] == [source["id"]]
        with pytest.raises(ApiError) as missing:
            blocks.create_block(
                db,
                app_row["id"],
                "pages.page",
                source["id"],
                owner["id"],
                "page_link",
                "",
                properties={"page_id": "missing"},
            )
        assert missing.value.status == 422
        blocks.delete_block(db, app_row["id"], link["id"], owner["id"])
        assert links.backlinks(db, app_row["id"], target["id"]) == []
    base = f"/api/v1/apps/{app_row['id']}/pages"
    source2 = client.post(
        base, json={"title": "Second"}, headers={"X-CSRF-Token": csrf}
    ).get_json()["data"]["page"]
    target2 = client.post(
        base, json={"title": "Target 2"}, headers={"X-CSRF-Token": csrf}
    ).get_json()["data"]["page"]
    created = client.post(
        f"/api/v1/apps/{app_row['id']}/blocks/pages.page/{source2['id']}",
        json={"type": "page_link", "properties": {"page_id": target2["id"]}},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    backlinks = client.get(base + f"/{target2['id']}/backlinks")
    assert backlinks.status_code == 200
    assert backlinks.get_json()["data"]["backlinks"][0]["page_id"] == source2["id"]
