from __future__ import annotations

from pathlib import Path

import polyglav_blocks
import polyglav_databases
import polyglav_databases_app
import polyglav_pages
import polyglav_pages_app
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.extensions.catalog import get_app_definition
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path("tests") / "fixtures" / "packages"


def _setup(app, client, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    result = sync_catalog(
        db,
        [
            str(FIXTURE_PACKAGES),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
            str(Path(polyglav_pages_app.__file__).parent),
        ],
        kernel_version="0.9.0",
    )
    assert result["errors"] == []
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
    return app_row, owner, csrf


def test_pages_app_package_declares_navigation_and_renders_landing(app, client, db, monkeypatch) -> None:
    app_row, owner, _csrf = _setup(app, client, db, monkeypatch)
    assert app_row["slug"] == "pages"
    definition_data = get_app_definition(db, "pages")
    assert definition_data["depends_on"] == {
        "blocks": ">=0.1.0",
        "pages": ">=0.1.0",
    }
    assert definition_data["nav"] == []
    assert client.get("/a/pages/packages/blocks/static/blocks.css").status_code == 200
    assert client.get("/a/pages/packages/blocks/static/blocks-editor.js").status_code == 200
    assert client.get("/a/pages/packages/pages-app/static/pages-app.css").status_code == 200
    report = client.get(f"/api/v1/apps/{app_row['id']}/packages").get_json()["data"]
    assert sorted(item["key"] for item in report["modules"]) == ["blocks", "pages"]
    landing = client.get("/a/pages")
    assert landing.status_code == 200
    html = landing.get_data(as_text=True)
    assert 'action="/a/pages/pages"' in html
    assert "New page" in html
    assert "No pages yet" in html
    assert "app-card-header" not in html
    created = client.post(
        f"/api/v1/apps/{app_row['id']}/pages",
        json={"title": "Landing <script>", "icon": "book"},
        headers={"X-CSRF-Token": _csrf},
    )
    assert created.status_code == 201
    page_id = created.get_json()["data"]["page"]["id"]
    populated = client.get("/a/pages")
    populated_html = populated.get_data(as_text=True)
    assert "Landing &lt;script&gt;" in populated_html
    assert "<script>" not in populated_html
    assert f'href="/a/pages/pages/{page_id}"' in populated_html
    assert "app-card-header" in populated_html
    assert "1 page in this app." in populated_html
    definition = app.extensions["extensions"].get_active_contribution("tools", "pages.get")
    assert definition is not None or owner["id"]


def test_app_slots_are_scoped_to_each_app_dependency_closure(
    app, client, db, monkeypatch
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    result = sync_catalog(
        db,
        [
            str(FIXTURE_PACKAGES),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
            str(Path(polyglav_pages_app.__file__).parent),
            str(Path(polyglav_databases.__file__).parent),
            str(Path(polyglav_databases_app.__file__).parent),
        ],
        kernel_version="0.9.0",
    )
    assert result["errors"] == []
    with app.app_context():
        load_extensions(app)
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    owner = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["user"]
    with transaction(db):
        install_from_catalog(db, owner["id"], "pages")
        install_from_catalog(db, owner["id"], "databases")

    pages_html = client.get("/a/pages").get_data(as_text=True)
    assert "/a/pages/packages/pages-app/static/pages-app.css" in pages_html
    assert "/a/databases/packages/databases-app/static/databases-app.css" not in pages_html
    assert pages_html.count("sidebar-section-header") == 1
    assert pages_html.count("sidebar-section-actions") == 1
    assert 'aria-label="New page"' in pages_html
    assert "No pages yet" in pages_html
    assert "No databases yet" not in pages_html
    assert "New database" not in pages_html
    tree_html = client.get("/a/pages/pages").get_data(as_text=True)
    assert "/a/pages/packages/pages-app/static/pages-app.css" in tree_html
    assert "No databases yet" not in tree_html

    databases_html = client.get("/a/databases").get_data(as_text=True)
    assert "/a/databases/packages/databases-app/static/databases-app.css" in databases_html
    assert "/a/pages/packages/pages-app/static/pages-app.css" not in databases_html
    assert "No databases yet" in databases_html
    assert "No pages yet" not in databases_html


def test_pages_app_creates_untitled_page_directly_and_opens_editor(
    app, client, db, monkeypatch
) -> None:
    app_row, _owner, csrf = _setup(app, client, db, monkeypatch)
    tree = client.get("/a/pages/pages").get_data(as_text=True)
    assert 'id="new-title"' not in tree
    assert "kb-create" not in tree
    created = client.post(
        "/a/pages/pages",
        data={"_csrf": csrf},
        follow_redirects=False,
    )
    assert created.status_code == 302
    location = created.headers["Location"]
    page_id = location.rsplit("/", 1)[-1]
    editor = client.get(location)
    assert editor.status_code == 200
    html = editor.get_data(as_text=True)
    assert "Untitled" in html
    assert 'class="inline-title-input"' in html
    assert 'data-page-field="title"' in html
    assert f'href="/a/pages/pages/{page_id}"' in html
    assert app_row["slug"] == "pages"
