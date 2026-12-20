from __future__ import annotations

import io
import re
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


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _setup(app, client, db, monkeypatch):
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
    created = client.post(
        f"/api/v1/apps/{app_row['id']}/databases",
        json={"title": "Notes"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["database"]
    client.post(
        f"/api/v1/apps/{app_row['id']}/databases/{created['id']}/attributes",
        json={"name": "Status", "type": "select", "key": "status", "config": {"options": ["Draft", "Done"]}},
        headers={"X-CSRF-Token": csrf},
    )
    return app_row, owner, csrf, created


def test_record_comments_history_restore_and_page_reference_controls(app, client, db, monkeypatch) -> None:
    app_row, owner, csrf, database = _setup(app, client, db, monkeypatch)
    base = f"/api/v1/apps/{app_row['id']}"
    record = client.post(
        f"{base}/databases/{database['id']}/records",
        json={"title": "Initial", "values": {"status": "Draft"}},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["record"]
    updated = client.patch(
        f"{base}/records/{record['id']}",
        json={"title": "Changed", "values": {"status": "Done"}},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200
    upload = client.post(
        f"{base}/files",
        data={"file": (io.BytesIO(b"attachment"), "note.txt", "text/plain")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    file_id = upload.get_json()["data"]["file"]["id"]
    comment = client.post(
        f"{base}/comments",
        json={
            "target_type": "databases.record",
            "target_id": record["id"],
            "anchor": {"field": "status"},
            "body": "Mention @owner@example.com",
            "attachment_ids": [file_id],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert comment.status_code == 201
    page = client.get(f"/a/databases/databases/{database['id']}/records/{record['id']}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Changed" in html and "data-record-editor" in html
    assert "data-comments-panel" in html and "note.txt" in html
    assert "Mention @owner@example.com" in html
    assert "data-record-delete" in html
    # History page lists snapshots and restore form.
    history = client.get(
        f"/a/databases/databases/{database['id']}/records/{record['id']}/history"
    )
    assert history.status_code == 200
    history_html = history.get_data(as_text=True)
    assert "1.2" in history_html and "restore" in history_html
    assert "View version" in history_html and "Mark major" in history_html
    assert "Initial version" in history_html or "Title:" in history_html
    marked = client.post(
        f"/a/databases/databases/{database['id']}/records/{record['id']}/history/mark-major",
        data={"_csrf": _csrf(history_html), "label": "Release"},
        follow_redirects=True,
    )
    assert marked.status_code == 200 and "Version marked major." in marked.get_data(as_text=True)
    revision_rows = db.execute(
        "SELECT id, kind, label FROM revisions WHERE app_id = ? AND target_type = 'databases.record' AND target_id = ? ORDER BY revision_number ASC",
        (app_row["id"], record["id"]),
    ).fetchall()
    latest_row = revision_rows[-1]
    assert latest_row["kind"] == "major" and latest_row["label"] == "Release"
    version_page = client.get(
        f"/a/databases/databases/{database['id']}/records/{record['id']}/history/version/{latest_row['id']}"
    ).get_data(as_text=True)
    assert "Version 2.0" in version_page and "Major" in version_page and "Release" in version_page
    assert "Changes" in version_page and "Back to history" in version_page
    first_id = str(revision_rows[0]["id"])
    restored = client.post(
        f"/a/databases/databases/{database['id']}/records/{record['id']}/history/{first_id}/restore",
        data={"_csrf": _csrf(history_html)},
        follow_redirects=True,
    )
    assert restored.status_code == 200
    assert "Record restored." in restored.get_data(as_text=True)
    current = client.get(f"{base}/records/{record['id']}").get_json()["data"]["record"]
    assert current["title"] == "Initial"
    assert current["values"]["status"] == "Draft"
    assert client.get(f"/a/databases/trash").status_code == 200
    assert owner["id"]
