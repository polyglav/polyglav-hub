from __future__ import annotations

from pathlib import Path

import polyglav_blocks
import polyglav_pages
import polyglav_pages_app
from polyglav_blocks import services as blocks
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.comments import create_comment
from polyglav_hub.domain.files import store_file
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_pages import services as pages

FIXTURE_PACKAGES = Path("tests") / "fixtures" / "packages"


def test_pages_editor_renders_page_and_block_comments_with_controls(app, client, db, monkeypatch) -> None:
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
    with app.app_context(), transaction(db):
        app_row = install_from_catalog(db, owner["id"], "pages")
        page = pages.create_page(db, app_row["id"], owner["id"], "Commented")
        block = blocks.create_block(
            db, app_row["id"], "pages.page", page["id"], owner["id"], "paragraph", "Block text"
        )
        stored = store_file(
            db, app_row["id"], owner["id"], "note.txt", "text/plain", b"note",
            data_dir=app.config["DATA_DIR"], max_bytes=100,
        )
        create_comment(
            db, app_row["id"], owner["id"], "pages.page", page["id"],
            "Page <script>alert(1)</script>", attachment_ids=[stored["id"]],
        )
        create_comment(
            db, app_row["id"], owner["id"], "pages.block", block["id"],
            "Block thread comment", attachment_ids=[stored["id"]],
        )
    response = client.get(f"/a/pages/pages/{page['id']}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Page &lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>alert(1)</script>" not in html
    assert "Block thread comment" in html
    assert "Page &lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert html.count('data-comments-panel') >= 2
    assert 'data-target-type="pages.page"' in html
    assert 'data-target-type="pages.block"' in html
    assert "data-block-comment-template" in html
    assert "data-block-comment-popover" in html
    assert "data-block-comment" in html
    assert "block-comment-count" in html
    assert "data-comment-edit-toggle" in html
    assert "data-comment-form" in html
    assert "data-comment-input" in html
    assert "data-comment-attach" in html
    assert "data-comment-chips" in html
    assert "js/comments.js" in html
    assert "note.txt" in html


def test_block_comment_popover_has_no_title_or_extra_padding() -> None:
    root = Path(polyglav_pages_app.__file__).parent
    script = (root / "static" / "pages-editor.js").read_text()
    styles = (root / "static" / "pages-app.css").read_text()
    assert "block-comment-popover-header" not in script
    assert "pages.block_comments" not in script
    assert "block-comment-popover-header" not in styles
    assert ".block-comment-popover {" in styles
    assert "padding: 0;" in styles.split(".block-comment-popover {", 1)[1].split("}", 1)[0]
