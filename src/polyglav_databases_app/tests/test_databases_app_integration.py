from __future__ import annotations

import io
from pathlib import Path

import polyglav_blocks
import polyglav_databases
import polyglav_databases_app
import polyglav_pages
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog


def test_databases_app_archive_roundtrip_and_accessibility(app, client, db, monkeypatch) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(
        db,
        [
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
            str(Path(polyglav_databases.__file__).parent),
            str(Path(polyglav_databases_app.__file__).parent),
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
        app_row = install_from_catalog(db, owner["id"], "databases")
    base = f"/api/v1/apps/{app_row['id']}/databases"
    database = client.post(base, json={"title": "Integration"}, headers={"X-CSRF-Token": csrf}).get_json()["data"]["database"]
    attr = client.post(
        f"{base}/{database['id']}/attributes",
        json={"name": "Status", "type": "select", "key": "status", "config": {"options": ["Draft", "Done"]}},
        headers={"X-CSRF-Token": csrf},
    )
    record = client.post(
        f"{base}/{database['id']}/records",
        json={"title": "Archive record", "values": {"status": "Done"}},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["record"]
    view = client.post(
        f"{base}/{database['id']}/views",
        json={"name": "Done", "type": "table", "config": {"filters": [{"field": "status", "operator": "is", "value": "Done"}]}},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["view"]
    comment = client.post(
        f"/api/v1/apps/{app_row['id']}/comments",
        json={"target_type": "databases.record", "target_id": record["id"], "body": "Archive comment"},
        headers={"X-CSRF-Token": csrf},
    )
    assert comment.status_code == 201
    page_html = client.get(
        f"/a/databases/databases/{database['id']}?view={view['id']}"
    ).get_data(as_text=True)
    assert "Archive record" in page_html and "data-filter-form" in page_html
    assert page_html.count('<p class="menu-label">Filters</p>') == 1
    assert page_html.count('<p class="menu-label">Sorts</p>') == 1
    assert page_html.count('class="trigger-badge"') == 1
    assert 'aria-label="Filter, 1 active"' in page_html
    assert 'class="trigger-badge" aria-hidden="true">1</span>' in page_html
    archive = client.get(f"/api/v1/apps/{app_row['id']}/export")
    assert archive.status_code == 200
    archive_bytes = archive.data
    removed = client.post(
        f"/api/v1/apps/{app_row['id']}/uninstall",
        json={"confirm_slug": "databases", "archive_confirmed": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert removed.status_code == 200
    imported = client.post(
        "/api/v1/apps/import",
        data={"file": (io.BytesIO(archive_bytes), "databases.zip")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert imported.status_code == 201
    new_app_id = imported.get_json()["data"]["app"]["id"]
    assert new_app_id != app_row["id"]
    imported_dbs = client.get(f"/api/v1/apps/{new_app_id}/databases").get_json()["data"]["databases"]
    assert imported_dbs[0]["title"] == "Integration"
    imported_records = client.get(
        f"/api/v1/apps/{new_app_id}/databases/{imported_dbs[0]['id']}/records"
    ).get_json()["data"]["records"]
    assert imported_records[0]["title"] == "Archive record"
    assert attr.status_code == 201
