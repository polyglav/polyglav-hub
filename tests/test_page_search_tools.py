from __future__ import annotations

from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_pages
from polyglav_hub.db import transaction
from tests.support import declare_app_modules
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.search import reindex_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.domain.trash import restore_trash
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_blocks import services as blocks
from polyglav_pages import services as pages, trash as page_trash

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
        outsider = create_user(db, "outsider@example.com", "Outsider", "a long password")
        app_row = install_from_catalog(db, owner["id"], "sample-app")
        declare_app_modules(db, app_row["id"], ['pages'])
    return app_row, owner, outsider, csrf


def test_page_search_incremental_reindex_and_trash(app, client, db, monkeypatch) -> None:
    app_row, owner, outsider, csrf = _setup(app, client, db, monkeypatch)
    with app.app_context(), transaction(db):
        page = pages.create_page(db, app_row["id"], owner["id"], "Launch plan")
        block = blocks.create_block(
            db, app_row["id"], "pages.page", page["id"], owner["id"], "paragraph", "Unique zebra phrase"
        )
    results = client.get(f"/api/v1/search?q=zebra&scope=app&app_id={app_row['id']}")
    assert results.status_code == 200
    assert results.get_json()["data"]["results"][0]["source_id"] == page["id"]
    user_client = app.test_client()
    user_csrf = user_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    login = user_client.post(
        "/api/v1/auth/login",
        json={"email": "outsider@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": user_csrf},
    )
    assert login.status_code == 200
    hidden = user_client.get("/api/v1/search?q=zebra&scope=global")
    assert hidden.status_code == 200
    assert hidden.get_json()["data"]["results"] == []
    with app.app_context(), transaction(db):
        blocks.update_block(db, app_row["id"], block["id"], text="Updated giraffe phrase")
    assert client.get(f"/api/v1/search?q=zebra&scope=app&app_id={app_row['id']}").get_json()["data"]["results"][0:1] == []
    assert client.get(f"/api/v1/search?q=giraffe&scope=app&app_id={app_row['id']}").get_json()["data"]["results"]
    with app.app_context(), transaction(db):
        entry = page_trash.delete_page(db, app_row["id"], page["id"], owner["id"])
    assert client.get(f"/api/v1/search?q=giraffe&scope=global").get_json()["data"]["results"] == []
    with app.app_context(), transaction(db):
        restore_trash(db, app_row["id"], entry["id"])
    assert client.get(f"/api/v1/search?q=giraffe&scope=global").get_json()["data"]["results"]
    with app.app_context(), transaction(db):
        count = reindex_app(db, app_row["id"])
    assert count >= 2
    assert outsider["id"] != owner["id"]
    assert client.get(f"/api/v1/search?q=giraffe&scope=global").get_json()["data"]["results"]


def test_page_tools_use_trusted_context_and_enforce_permissions(app, client, db, monkeypatch) -> None:
    app_row, owner, outsider, _csrf = _setup(app, client, db, monkeypatch)
    registry = app.extensions["extensions"]
    with app.app_context():
        create_tool = registry.get_active_contribution("tools", "pages.create")["value"]
    with app.app_context():
        created = registry.get_active_contribution("tools", "pages.create")["value"]["handler"](
            {"connection": db, "app_id": app_row["id"], "user_id": owner["id"], "request_id": "r1"},
            {"title": "Tool page"},
        )
        page = created["page"]
        block_handle = registry.get_active_contribution("tools", "pages.create_block")["value"]["handler"]
        block = block_handle(
            {"connection": db, "app_id": app_row["id"], "user_id": owner["id"]},
            {"page_id": page["id"], "type": "paragraph", "text": "Tool body"},
        )
        assert block["block"]["text"] == "Tool body"
        found = registry.get_active_contribution("tools", "pages.search")["value"]["handler"](
            {"connection": db, "app_id": app_row["id"], "user_id": owner["id"]},
            {"query": "Tool", "limit": 500},
        )
        assert found["limit"] == 50
        assert found["pages"][0]["id"] == page["id"]
        with pytest.raises(ApiError) as outsider_error:
            registry.get_active_contribution("tools", "pages.get")["value"]["handler"](
                {"connection": db, "app_id": app_row["id"], "user_id": outsider["id"]},
                {"page_id": page["id"]},
            )
        assert outsider_error.value.status == 403
        with pytest.raises(ApiError):
            registry.get_active_contribution("tools", "pages.create")["value"]["handler"](
                {"connection": db, "user_id": owner["id"]},
                {"title": "Missing app id"},
            )
