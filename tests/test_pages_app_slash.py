from __future__ import annotations

import re
from pathlib import Path

import polyglav_blocks
import polyglav_pages
import polyglav_pages_app
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_pages import services as pages

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def test_pages_editor_renders_slash_menu_with_all_types_and_keyboard_script(app, client, db, monkeypatch) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(
        db,
        [
            str(FIXTURE_PACKAGES),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
            str(Path(polyglav_pages_app.__file__).parent),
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
        app_row = install_from_catalog(db, owner["id"], "pages")
        root = pages.create_page(db, app_row["id"], owner["id"], "Root")
        pages.create_page(db, app_row["id"], owner["id"], "Target")
    html = client.get(f"/a/pages/pages/{root['id']}").get_data(as_text=True)
    assert "data-slash-menu" in html
    assert 'role="listbox"' in html
    for block_type in (
        "paragraph", "heading", "task", "page_link", "file", "image", "divider"
    ):
        assert f'data-slash-type="{block_type}"' in html
    assert "Target" in html
    assert "Heading 3" in html
    assert "data-page-picker" in html
    assert "data-slash-option" not in html or "kb-slash-option" in html
    page_script = (Path(polyglav_pages_app.__file__).parent / "static" / "pages-editor.js").read_text()
    assert "/a/pages/packages/blocks/static/blocks-editor.js" in html
    assert "blocksEditorUrl" in page_script
    block_script = (Path(__file__).parents[1] / "src" / "polyglav_blocks" / "static" / "blocks-editor.js").read_text()
    for marker in (
        "openSlashFor", "ArrowDown", "ArrowUp", "Escape", "aria-selected",
        "applySlash", "data-page-id", "data-slash-type", "markdownShortcuts",
    ):
        assert marker in block_script
