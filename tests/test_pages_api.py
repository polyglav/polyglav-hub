from __future__ import annotations

from pathlib import Path

import polyglav_blocks
import polyglav_pages
from polyglav_hub.db import transaction
from tests.support import declare_app_modules
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_hub.migrations import apply_migrations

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
        kernel_version="0.9.0",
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


def test_pages_api_tree_kinds_and_permissions(app, client, db, monkeypatch) -> None:
    app_row, _owner, csrf = _setup(app, client, db, monkeypatch)
    base = f"/api/v1/apps/{app_row['id']}"
    kind = client.post(
        base + "/page-kinds",
        json={
            "key": "proposal",
            "name": "Proposal",
            "schema": {"fields": [{"key": "status", "type": "string", "required": True}]},
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert kind.status_code == 201
    created = client.post(
        base + "/pages",
        json={"title": "Root", "kind": "proposal", "metadata": {"status": "draft"}},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    root = created.get_json()["data"]["page"]
    child = client.post(
        base + "/pages",
        json={"title": "Child", "parent_id": root["id"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert child.status_code == 201
    child_data = child.get_json()["data"]["page"]
    updated = client.patch(
        base + f"/pages/{root['id']}",
        json={"title": "Renamed", "metadata": {"status": "published"}},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200
    moved = client.post(
        base + f"/pages/{child_data['id']}/move",
        json={"parent_id": None, "position": 2},
        headers={"X-CSRF-Token": csrf},
    )
    assert moved.status_code == 200
    reordered = client.post(
        base + "/pages/reorder",
        json={"parent_id": None, "page_ids": [root["id"], child_data["id"]]},
        headers={"X-CSRF-Token": csrf},
    )
    assert reordered.status_code == 200
    listed = client.get(base + "/pages").get_json()["data"]["pages"]
    assert {item["id"] for item in listed} == {root["id"], child_data["id"]}
    assert {item["key"] for item in client.get(base + "/page-kinds").get_json()["data"]["page_kinds"]} >= {
        "document",
        "proposal",
    }
    assert client.post(base + "/pages", json={"title": "No CSRF"}).status_code == 403
    invalid = client.post(
        base + "/pages",
        json={"title": "Missing metadata", "kind": "proposal"},
        headers={"X-CSRF-Token": csrf},
    )
    assert invalid.status_code == 422
    cross = client.get(f"/api/v1/apps/not-{app_row['id']}/pages")
    assert cross.status_code in {403, 404}
