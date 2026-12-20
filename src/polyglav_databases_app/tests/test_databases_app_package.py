from __future__ import annotations

from pathlib import Path

import polyglav_blocks
import polyglav_databases
import polyglav_databases_app
import polyglav_pages
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.catalog import get_app_definition
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog


def _setup(app, client, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    result = sync_catalog(
        db,
        [
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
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
        app_row = install_from_catalog(db, owner["id"], "databases")
    return app_row, owner, csrf


def test_databases_app_package_navigation_landing_and_assets(app, client, db, monkeypatch) -> None:
    app_row, owner, _csrf = _setup(app, client, db, monkeypatch)
    assert app_row["slug"] == "databases"
    definition = get_app_definition(db, "databases")
    assert definition["depends_on"] == {"databases": ">=0.1.0"}
    assert definition["nav"] == []
    landing = client.get("/a/databases")
    assert landing.status_code == 200
    html = landing.get_data(as_text=True)
    assert 'action="/a/databases/databases"' in html
    assert "New database" in html
    assert "No databases yet" in html
    assert "app-card-header" not in html
    created = client.post(
        f"/api/v1/apps/{app_row['id']}/databases",
        json={"title": "Recipes <script>", "description": "Food"},
        headers={"X-CSRF-Token": _csrf},
    )
    assert created.status_code == 201
    database_id = created.get_json()["data"]["database"]["id"]
    populated = client.get("/a/databases").get_data(as_text=True)
    assert "Recipes &lt;script&gt;" in populated
    assert "<script>" not in populated
    assert f'href="/a/databases/databases/{database_id}"' in populated
    assert "app-card-header" in populated
    assert "1 database in this app." in populated
    assert client.get("/a/databases/databases").status_code == 405
    detail_html = client.get(f"/a/databases/databases/{database_id}").get_data(as_text=True)
    assert "Archive database" in detail_html
    assert f"/a/databases/databases/{database_id}/delete" in detail_html
    archived = client.post(
        f"/a/databases/databases/{database_id}/delete",
        data={"_csrf": _csrf},
        follow_redirects=False,
    )
    assert archived.status_code == 302
    assert db.execute(
        "SELECT deleted_at FROM databases WHERE id = ?", (database_id,)
    ).fetchone()["deleted_at"] is not None
    assert client.get("/a/databases/packages/databases-app/static/databases-app.css").status_code == 200
    assert client.get("/a/databases/packages/databases-app/static/databases-app.js").status_code == 200
    assert owner["id"]


def test_databases_app_creates_untitled_database_and_edits_header_inline(
    app, client, db, monkeypatch
) -> None:
    app_row, _owner, csrf = _setup(app, client, db, monkeypatch)
    landing_html = client.get("/a/databases").get_data(as_text=True)
    assert 'id="database-title"' not in landing_html
    assert "db-create-form" not in landing_html
    created = client.post(
        "/a/databases/databases",
        data={"_csrf": csrf},
        follow_redirects=False,
    )
    assert created.status_code == 302
    location = created.headers["Location"]
    database_id = location.rsplit("/", 1)[-1]
    page = client.get(location)
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Untitled database" in html
    assert 'data-database-field="title"' in html
    assert 'data-database-field="icon"' in html
    assert "data-icon-picker" in html
    assert "data-icon-choice" in html
    assert '<select id="database-icon"' not in html
    assert 'data-database-status' in html
    assert 'data-database-title-trigger' in html
    assert 'class="inline-title-input db-title-input"' in html
    assert 'data-database-field="title"' in html and " hidden>" in html
    assert '<span class="badge">Database</span>' not in html
    assert app_row["slug"] == "databases"
    script = (
        Path(polyglav_databases_app.__file__).parent / "static" / "databases-app.js"
    ).read_text(encoding="utf-8")
    for marker in ("initDatabaseHeader", "data-database-field", "data-database-title-trigger", "showTitleEditor", "databases.title_required"):
        assert marker in script
    assert database_id
