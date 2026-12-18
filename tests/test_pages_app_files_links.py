from __future__ import annotations

from pathlib import Path

import polyglav_blocks
import polyglav_pages
import polyglav_pages_app
from polyglav_blocks import services as blocks
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.files import store_file
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_pages import services as pages
from polyglav_pages.trash import delete_page

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def test_pages_app_renders_links_images_files_and_missing_references(app, client, db, monkeypatch) -> None:
    from polyglav_hub.extensions import discovery as d
    monkeypatch.setattr(d.importlib.metadata, "entry_points", lambda **kwargs: [])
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
    with app.app_context(), transaction(db):
        app_row = install_from_catalog(db, owner["id"], "pages")
        root = pages.create_page(db, app_row["id"], owner["id"], "Root")
        target = pages.create_page(db, app_row["id"], owner["id"], "Linked <page>")
        stored = store_file(
            db, app_row["id"], owner["id"], "picture.png", "image/png", b"image",
            data_dir=app.config["DATA_DIR"], max_bytes=1000,
        )
        blocks.create_block(
            db, app_row["id"], "pages.page", root["id"], owner["id"], "page_link", "",
            properties={"page_id": target["id"]},
        )
        blocks.create_block(
            db, app_row["id"], "pages.page", root["id"], owner["id"], "image", "",
            properties={"file_id": stored["id"]},
        )
    response = client.get(f"/a/pages/pages/{root['id']}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Linked &lt;page&gt;" in html
    assert f"/a/pages/pages/{target['id']}" in html
    assert "picture.png" in html
    assert f"/api/v1/apps/{app_row['id']}/files/{stored['id']}" in html
    assert 'class="kb-image"' in html
    assert "data-page-upload-submit" not in html
    script = (Path(__file__).parents[1] / "src" / "polyglav_blocks" / "static" / "blocks-editor.js").read_text()
    for marker in ("FormData", "/files", "file_id", "data-block-file-link", "blockLinkMissing"):
        assert marker in script
    # Removing references shows explicit missing states instead of broken controls.
    with app.app_context(), transaction(db):
        delete_page(db, app_row["id"], target["id"], owner["id"])
        db.execute("UPDATE files SET deleted_at = 'now' WHERE id = ?", (stored["id"],))
    missing = client.get(f"/a/pages/pages/{root['id']}").get_data(as_text=True)
    assert "Missing page" in missing
    assert "Missing file" in missing
