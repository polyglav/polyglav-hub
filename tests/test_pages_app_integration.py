from __future__ import annotations

import io
from pathlib import Path

import polyglav_blocks
import polyglav_pages
import polyglav_pages_app
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _setup(app, client, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(
        db,
        [
            str(FIXTURE_PACKAGES),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
            str(Path(polyglav_pages_app.__file__).parent),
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
        member = create_user(db, "member@example.com", "Member", "a long password")
        app_row = install_from_catalog(db, owner["id"], "pages")
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_row["id"], member["id"]),
        )
    return app_row, owner, member, csrf


def test_pages_app_end_to_end_flow_archive_remapping_and_accessibility(app, client, db, monkeypatch) -> None:
    app_row, owner, member, csrf = _setup(app, client, db, monkeypatch)
    base = f"/api/v1/apps/{app_row['id']}"
    root = client.post(
        base + "/pages",
        json={"title": "Launch <plan>"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["page"]
    child = client.post(
        base + "/pages",
        json={"title": "Child page", "parent_id": root["id"]},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["page"]
    upload = client.post(
        base + "/files",
        data={"file": (io.BytesIO(b"diagram"), "diagram.png", "image/png")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert upload.status_code == 201
    file_id = upload.get_json()["data"]["file"]["id"]
    image = client.post(
        base + f"/blocks/pages.page/{root['id']}",
        json={"type": "image", "text": "", "properties": {"file_id": file_id}},
        headers={"X-CSRF-Token": csrf},
    )
    link = client.post(
        base + f"/blocks/pages.page/{root['id']}",
        json={"type": "page_link", "text": "", "properties": {"page_id": child["id"]}},
        headers={"X-CSRF-Token": csrf},
    )
    assert image.status_code == 201 and link.status_code == 201
    comment = client.post(
        base + "/comments",
        json={
            "target_type": "pages.page",
            "target_id": root["id"],
            "anchor": {"block_id": image.get_json()["data"]["block"]["id"]},
            "body": "Mention @member@example.com",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert comment.status_code == 201
    member_client = app.test_client()
    member_csrf = member_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    member_client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": member_csrf},
    )
    inbox = member_client.get("/api/v1/notifications")
    assert inbox.status_code == 200 and inbox.get_json()["data"]["unread_count"] >= 1
    snapshot = client.post(
        base + f"/pages/{root['id']}/snapshot",
        json={"coalesce": False, "reason": "integration"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["revision"]
    client.patch(
        base + f"/pages/{root['id']}",
        json={"title": "Temporary title"},
        headers={"X-CSRF-Token": csrf},
    )
    restored_revision = client.post(
        base + f"/revisions/{snapshot['id']}/restore",
        json={},
        headers={"X-CSRF-Token": csrf},
    )
    assert restored_revision.status_code == 200
    assert client.get(base + f"/pages/{root['id']}").get_json()["data"]["page"]["title"] == "Launch <plan>"
    deleted = client.delete(
        base + f"/pages/{child['id']}", headers={"X-CSRF-Token": csrf}
    )
    assert deleted.status_code == 200
    trash_id = deleted.get_json()["data"]["trash_entry"]["id"]
    assert client.post(
        base + f"/trash/{trash_id}/restore",
        json={},
        headers={"X-CSRF-Token": csrf},
    ).status_code == 200
    assert client.get(base + f"/pages/{child['id']}/backlinks").get_json()["data"]["backlinks"]
    search = client.get("/api/v1/search?q=Launch&scope=global")
    assert search.status_code == 200 and search.get_json()["data"]["results"]
    registry = app.extensions["extensions"]
    with app.app_context():
        read_tool = registry.get_active_contribution("tools", "pages.get")["value"]["handler"]
        page_result = read_tool(
            {"connection": db, "app_id": app_row["id"], "user_id": owner["id"]},
            {"page_id": root["id"]},
        )
        assert page_result["page"]["title"] == "Launch <plan>"
    # Accessibility and real-screen coverage.
    editor_response = client.get(f"/a/pages/pages/{root['id']}")
    editor_html = editor_response.get_data(as_text=True)
    assert editor_response.status_code == 200
    assert "Launch &lt;plan&gt;" in editor_html
    assert "<plan>" not in editor_html
    assert "data-block-status" in editor_html and 'role="status"' in editor_html
    assert 'aria-live="polite"' in editor_html
    assert "data-comments-panel" in editor_html
    assert "data-slash-menu" in editor_html
    assert "data-block-id=" in editor_html
    assert "data-block-menu" in editor_html
    assert "data-block-comment-template" in editor_html
    assert "/a/pages/packages/blocks/static/blocks-editor.js" in editor_html
    assert 'aria-current="page"' in editor_html
    for path in (
        f"/a/pages/pages/{root['id']}/backlinks",
        f"/a/pages/pages/{root['id']}/history",
        f"/a/pages/pages/{root['id']}/settings",
        "/a/pages/page-kinds",
    ):
        assert client.get(path).status_code == 200
    # Archive roundtrip remaps Pages ids, files, comments, and revisions.
    archive = client.get(base + "/export")
    assert archive.status_code == 200
    archive_bytes = archive.data
    uninstalled = client.post(
        base + "/uninstall",
        json={"confirm_slug": "pages", "archive_confirmed": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert uninstalled.status_code == 200
    for table in ("blocks", "pages", "page_links", "page_kinds"):
        assert db.execute(
            f"SELECT COUNT(*) FROM {table} WHERE app_id = ?", (app_row["id"],)
        ).fetchone()[0] == 0
    imported = client.post(
        "/api/v1/apps/import",
        data={"file": (io.BytesIO(archive_bytes), "pages.zip")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_json()
    new_app_id = imported.get_json()["data"]["app"]["id"]
    assert new_app_id != app_row["id"]
    imported_pages = client.get(f"/api/v1/apps/{new_app_id}/pages").get_json()["data"]["pages"]
    imported_root = next(item for item in imported_pages if item["title"] == "Launch <plan>")
    imported_child = next(item for item in imported_pages if item["title"] == "Child page")
    assert imported_root["id"] != root["id"]
    assert imported_child["parent_id"] == imported_root["id"]
    imported_blocks = client.get(
        f"/api/v1/apps/{new_app_id}/blocks/pages.page/{imported_root['id']}"
    ).get_json()["data"]["blocks"]
    imported_image = next(item for item in imported_blocks if item["type"] == "image")
    imported_link = next(item for item in imported_blocks if item["type"] == "page_link")
    assert imported_image["properties"]["file_id"] != file_id
    assert imported_link["properties"]["page_id"] == imported_child["id"]
    assert client.get(f"/api/v1/apps/{new_app_id}/pages/{imported_child['id']}/backlinks").get_json()["data"]["backlinks"]
    imported_comments = db.execute(
        "SELECT * FROM comments WHERE app_id = ? AND target_type = 'pages.page'", (new_app_id,)
    ).fetchall()
    assert imported_comments[0]["target_id"] == imported_root["id"]
    imported_history = client.get(f"/api/v1/apps/{new_app_id}/pages/{imported_root['id']}/history")
    assert imported_history.get_json()["data"]["revisions"]
    assert client.get("/api/v1/search?q=Launch&scope=global").get_json()["data"]["results"]
    assert member["id"] != owner["id"]
