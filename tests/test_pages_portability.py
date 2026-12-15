from __future__ import annotations

import io
import zipfile
from pathlib import Path

import polyglav_blocks
import polyglav_pages
from polyglav_hub.db import transaction
from tests.support import declare_app_modules
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.comments import create_comment
from polyglav_hub.domain.files import store_file
from polyglav_hub.domain.uninstall import remove_file_blobs, uninstall_app
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_pages import links, revisions, services as pages
from polyglav_blocks import services as blocks

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"
CONSUMER_APP = Path(__file__).parent / "fixtures" / "module-consumer"


def _setup(app, client, db, monkeypatch):
    from polyglav_hub.extensions import discovery
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(
        db,
        [
            str(FIXTURE_PACKAGES),
            str(CONSUMER_APP),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
        ],
        kernel_version="0.6.0",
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
        app_row = install_from_catalog(db, owner["id"], "module-consumer-app")
    return app_row, owner, csrf


def test_pages_archive_roundtrip_remaps_ids_comments_and_revisions(app, client, db, monkeypatch) -> None:
    app_row, owner, csrf = _setup(app, client, db, monkeypatch)
    with app.app_context(), transaction(db):
        pages.create_kind(
            db,
            app_row["id"],
            "spec",
            "Spec",
            {"fields": [{"key": "status", "type": "string", "required": True}]},
        )
        root = pages.create_page(
            db, app_row["id"], owner["id"], "Spec root", kind="spec", metadata={"status": "draft"}
        )
        child = pages.create_page(db, app_row["id"], owner["id"], "Child", parent_id=root["id"])
        stored = store_file(
            db, app_row["id"], owner["id"], "diagram.png", "image/png", b"png-bytes",
            data_dir=app.config["DATA_DIR"], max_bytes=1000,
        )
        image = blocks.create_block(
            db, app_row["id"], "pages.page", root["id"], owner["id"], "image", "",
            properties={"file_id": stored["id"]},
        )
        link = blocks.create_block(
            db, app_row["id"], "pages.page", root["id"], owner["id"], "page_link", "",
            properties={"page_id": child["id"]},
        )
        comment = create_comment(
            db, app_row["id"], owner["id"], "pages.block", image["id"], "Check image",
            attachment_ids=[stored["id"]],
        )
        revision = revisions.snapshot_page(
            db, app_row["id"], root["id"], owner["id"], "save", coalesce=False
        )
    exported = client.get(f"/api/v1/apps/{app_row['id']}/export")
    assert exported.status_code == 200
    archive = exported.data
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        import json
        data = json.loads(bundle.read("data.json"))
        assert "pages.data" in data["extensions"]
        assert len(data["extensions"]["pages.data"]["pages"]) == 2
    with app.app_context(), transaction(db):
        result = uninstall_app(
            db,
            app_row["id"],
            owner["id"],
            confirm_slug="module-consumer-app",
            archive_confirmed=True,
        )
    remove_file_blobs(app.config["DATA_DIR"], result["storage_paths"])
    assert db.execute("SELECT COUNT(*) FROM pages WHERE app_id = ?", (app_row["id"],)).fetchone()[0] == 0
    imported = client.post(
        "/api/v1/apps/import",
        data={"file": (io.BytesIO(archive), "pages.zip")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_json()
    new_app_id = imported.get_json()["data"]["app"]["id"]
    assert new_app_id != app_row["id"]
    with app.app_context():
        new_pages = pages.list_pages(db, new_app_id)
        assert len(new_pages) == 2
        new_root = next(item for item in new_pages if item["title"] == "Spec root")
        new_child = next(item for item in new_pages if item["title"] == "Child")
        assert new_root["id"] != root["id"]
        assert new_child["parent_id"] == new_root["id"]
        assert new_root["metadata"] == {"status": "draft"}
        assert {item["key"] for item in pages.list_kinds(db, new_app_id)} >= {"document", "spec"}
        new_blocks = blocks.list_blocks(db, new_app_id, "pages.page", new_root["id"])
        image_block = next(item for item in new_blocks if item["type"] == "image")
        link_block = next(item for item in new_blocks if item["type"] == "page_link")
        assert image_block["properties"]["file_id"] != stored["id"]
        assert db.execute(
            "SELECT 1 FROM files WHERE id = ? AND app_id = ?",
            (image_block["properties"]["file_id"], new_app_id),
        ).fetchone()
        assert link_block["properties"]["page_id"] == new_child["id"]
        assert links.backlinks(db, new_app_id, new_child["id"])[0]["page_id"] == new_root["id"]
        comments = db.execute(
            "SELECT * FROM comments WHERE app_id = ? AND target_type = 'pages.block'", (new_app_id,)
        ).fetchall()
        assert len(comments) == 1
        assert comments[0]["target_id"] == image_block["id"]
        assert comments[0]["id"] != comment["id"]
        attachments = db.execute(
            "SELECT file_id FROM comment_attachments WHERE comment_id = ?", (comments[0]["id"],)
        ).fetchall()
        assert attachments[0]["file_id"] == image_block["properties"]["file_id"]
        rev_rows = revisions.history(db, new_app_id, new_root["id"])
        assert len(rev_rows) == 1
        assert rev_rows[0]["id"] != revision["id"]
        assert rev_rows[0]["data"]["page"]["id"] == new_root["id"]
        assert rev_rows[0]["data"]["blocks"][0]["id"] == new_blocks[0]["id"]
        assert rev_rows[0]["data"]["links"][0]["page_id"] == new_child["id"]
        restored = client.get(f"/api/v1/search?q=Spec&scope=global")
        assert restored.status_code == 200
        assert restored.get_json()["data"]["results"]
