from __future__ import annotations

import re
from pathlib import Path

import polyglav_blocks
import polyglav_pages
import polyglav_pages_app
from polyglav_blocks import services as blocks
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_pages import services as pages

FIXTURE_PACKAGES = Path("tests") / "fixtures" / "packages"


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
    with app.app_context(), transaction(db):
        app_row = install_from_catalog(db, owner["id"], "pages")
        page = pages.create_page(db, app_row["id"], owner["id"], "Editor <page>")
        block = blocks.create_block(
            db, app_row["id"], "pages.page", page["id"], owner["id"], "paragraph", "Hello body"
        )
    return app_row, owner, page, block, csrf


def test_pages_editor_renders_metadata_blocks_and_autosave_script(app, client, db, monkeypatch) -> None:
    app_row, owner, page, block, csrf = _setup(app, client, db, monkeypatch)
    response = client.get(f"/a/pages/pages/{page['id']}")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Editor &lt;page&gt;" in html
    assert "Hello body" in html
    assert "data-page-editor" in html
    assert "data-block-status" in html
    assert "data-page-version" in html
    assert "data-block-editor" in html
    assert "/a/pages/packages/pages-app/static/pages-editor.js" in html
    assert "/a/pages/packages/blocks/static/blocks-editor.js" in html
    assert f"/a/pages/pages/{page['id']}/history" in html
    script = (Path(polyglav_pages_app.__file__).parent / "static" / "pages-editor.js").read_text()
    for marker in ("initBlockEditors", "coalesce: true", "data-page-updated", "data-block-status", "PATCH", "blocksEditorUrl", "initInlineTitle", "saveTitle", "bindPageField"):
        assert marker in script
    template = Path(polyglav_pages_app.__file__).parent / "templates" / "editor.html"
    assert "kb-page" in template.read_text()
    updated = client.patch(
        f"/api/v1/apps/{app_row['id']}/pages/{page['id']}",
        json={"title": "Updated title"},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200
    snapshot = client.post(
        f"/api/v1/apps/{app_row['id']}/pages/{page['id']}/snapshot",
        json={"coalesce": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert snapshot.status_code == 201
    assert owner["id"] and block["id"]
    assert re.search("data-csrf", html)


def test_pages_editor_and_settings_use_icon_picker() -> None:
    editor = (Path(polyglav_pages_app.__file__).parent / "templates" / "editor.html").read_text(encoding="utf-8")
    settings = (Path(polyglav_pages_app.__file__).parent / "templates" / "settings.html").read_text(encoding="utf-8")
    assert "icon_picker" in editor and "data-page-field" in editor
    assert "icon_picker" in settings
    assert "<select" not in editor.split("page-title-inline", 1)[0]
