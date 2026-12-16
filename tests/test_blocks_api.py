from __future__ import annotations

import re
from pathlib import Path

import polyglav_blocks
from polyglav_hub.db import transaction
from tests.support import declare_app_modules
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions.context import ExtensionContext
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _csrf(client) -> str:
    return client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]


def _setup(app, client, db, monkeypatch):
    monkeypatch.setattr(
        "polyglav_hub.extensions.discovery.importlib.metadata.entry_points",
        lambda **kwargs: [],
    )
    from polyglav_hub.app import create_app
    data = Path(app.config["DATA_DIR"])
    # Replace app fixture's empty catalog with fixture and bundled modules.
    from polyglav_hub.db import connect
    from polyglav_hub.extensions import discovery
    from polyglav_hub.migrations import apply_migrations
    assert apply_migrations(db) is not None
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    result = sync_catalog(
        db,
        [str(FIXTURE_PACKAGES), str(Path(polyglav_blocks.__file__).parent)],
        kernel_version="0.7.0",
    )
    assert result["errors"] == []
    with app.app_context():
        load_extensions(app)
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    context = ExtensionContext(registry, "test")
    context.add_block_container(
        {
            "key": "test.container",
            "exists": lambda connection, app_id, container_id: container_id.startswith("doc-"),
            "can_access": lambda connection, app_id, container_id, user_id: True,
            "on_blocks_changed": lambda connection, app_id, container_id: None,
        }
    )
    csrf = _csrf(client)
    owner = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["user"]
    with transaction(db):
        app_row = install_from_catalog(db, owner["id"], "sample-app")
        declare_app_modules(db, app_row["id"], ['blocks'])
    return app_row, owner, csrf, registry


def test_blocks_api_crud_reorder_and_isolation(app, client, db, monkeypatch) -> None:
    app_row, owner, csrf, registry = _setup(app, client, db, monkeypatch)
    base = f"/api/v1/apps/{app_row['id']}/blocks/test.container/doc-1"
    created = client.post(
        base,
        json={"type": "paragraph", "text": "Hello"},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    block = created.get_json()["data"]["block"]
    task = client.post(
        base,
        json={"type": "task", "text": "Todo", "properties": {"checked": False}},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["block"]
    listed = client.get(base)
    assert [item["id"] for item in listed.get_json()["data"]["blocks"]] == [block["id"], task["id"]]
    reordered = client.post(
        base + "/reorder",
        json={"block_ids": [task["id"], block["id"]]},
        headers={"X-CSRF-Token": csrf},
    )
    assert reordered.status_code == 200
    assert [item["id"] for item in reordered.get_json()["data"]["blocks"]] == [task["id"], block["id"]]
    updated = client.patch(
        f"/api/v1/apps/{app_row['id']}/blocks/item/{task['id']}",
        json={"text": "Done", "properties": {"checked": True}},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200
    assert updated.get_json()["data"]["block"]["properties"]["checked"] is True
    assert client.post(base, json={"type": "unknown"}, headers={"X-CSRF-Token": csrf}).status_code == 422
    assert client.post(base, json={"type": "paragraph"}).status_code == 403
    # Inactive containers are rejected.
    registry.set_active_checker(lambda key: False)
    assert client.get(base).status_code == 422
    registry.set_active_checker(None)
    deleted = client.delete(
        f"/api/v1/apps/{app_row['id']}/blocks/item/{block['id']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert deleted.status_code == 200
    assert [item["id"] for item in client.get(base).get_json()["data"]["blocks"]] == [task["id"]]
    assert owner["id"]
    assert re.search(r"[0-9a-f-]{36}", task["id"])
