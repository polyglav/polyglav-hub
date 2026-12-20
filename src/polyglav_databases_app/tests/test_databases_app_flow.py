from __future__ import annotations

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
    return app_row, owner, csrf


def test_databases_app_index_creation_views_record_modes_and_designer(app, client, db, monkeypatch) -> None:
    app_row, owner, csrf = _setup(app, client, db, monkeypatch)
    landing = client.get("/a/databases")
    assert landing.status_code == 200
    landing_html = landing.get_data(as_text=True)
    assert "No databases yet" in landing_html
    assert "/a/databases/packages/databases-app/static/databases-app.css" in landing_html
    assert client.get("/a/databases/databases").status_code == 405
    created = client.post(
        "/a/databases/databases",
        data={"_csrf": _csrf(landing_html), "title": "Recipes", "description": "Food"},
        follow_redirects=False,
    )
    assert created.status_code == 302
    database_url = created.headers["Location"]
    database_id = database_url.rsplit("/", 1)[-1]
    main_page = client.get(database_url)
    assert main_page.status_code == 200
    html = main_page.get_data(as_text=True)
    assert "Recipes" in html
    assert "No records yet" in html
    assert "data-filter-form" in html and "data-sort-form" in html
    assert "db-view-add" in html
    assert 'name="group_by"' in html and 'name="date_field"' in html
    assert "data-view-quick-config" in html
    assert "data-quick-form-error" in html
    assert "data-open-mode-choice" in html
    assert "databases-app.js" in html

    base = f"/api/v1/apps/{app_row['id']}/databases/{database_id}"
    status = client.post(
        base + "/attributes",
        json={"name": "Status", "type": "select", "key": "status", "config": {"options": ["Draft", "Published"]}},
        headers={"X-CSRF-Token": csrf},
    )
    updated = client.post(
        base + "/attributes",
        json={"name": "Updated", "type": "date", "key": "updated"},
        headers={"X-CSRF-Token": csrf},
    )
    score = client.post(
        base + "/attributes",
        json={"name": "Score", "type": "number", "key": "score"},
        headers={"X-CSRF-Token": csrf},
    )
    assert status.status_code == updated.status_code == score.status_code == 201
    record = client.post(
        base + "/records",
        json={"title": "Bread", "values": {"status": "Published", "updated": "2026-12-18", "score": 5}},
        headers={"X-CSRF-Token": csrf},
    )
    assert record.status_code == 201
    record_id = record.get_json()["data"]["record"]["id"]
    client.post(
        base + "/records",
        json={"title": "Soup", "values": {"status": "Draft", "updated": "2026-12-19", "score": 3}},
        headers={"X-CSRF-Token": csrf},
    )
    table = client.get(database_url)
    table_html = table.get_data(as_text=True)
    assert "Bread" in table_html and "Soup" in table_html
    assert "db-table" in table_html and "db-add-column" in table_html
    assert "data-column-quick-type" in table_html and "data-column-config" in table_html
    assert "db-field-manager-popover" in table_html
    assert "data-field-list" in table_html and "data-field-visibility" in table_html
    assert "data-field-list-view" in table_html
    assert "data-field-edit-form" in table_html and "data-field-drag" in table_html
    views = client.get(base + "/views").get_json()["data"]["views"]
    default_view = views[0]
    title_only = client.post(
        base + "/views",
        json={"name": "Title only", "type": "table", "config": {"fields": ["title"], "field_order": ["score", "status"]}},
        headers={"X-CSRF-Token": csrf},
    )
    assert title_only.status_code == 201
    title_only_id = title_only.get_json()["data"]["view"]["id"]
    title_only_html = client.get(f"{database_url}?view={title_only_id}").get_data(as_text=True)
    assert '<th scope="col" data-field-key="title">Title</th>' in title_only_html
    assert 'data-field-key="status" hidden>Status</th>' in title_only_html
    assert 'data-field-key="score" hidden>Score</th>' in title_only_html
    assert 'data-field-visible="0"' in title_only_html
    assert '<td data-field-key="status" hidden>' in title_only_html
    board = client.post(
        base + "/views",
        json={"name": "By status", "type": "board", "config": {"group_by": "status"}},
        headers={"X-CSRF-Token": csrf},
    )
    assert board.status_code == 201
    board_id = board.get_json()["data"]["view"]["id"]
    calendar = client.post(
        base + "/views",
        json={"name": "Calendar", "type": "calendar", "config": {"date_field": "updated"}},
        headers={"X-CSRF-Token": csrf},
    )
    assert calendar.status_code == 201
    calendar_id = calendar.get_json()["data"]["view"]["id"]
    gallery = client.post(
        base + "/views",
        json={"name": "Gallery", "type": "gallery", "config": {"fields": ["status"], "open_mode": "center"}},
        headers={"X-CSRF-Token": csrf},
    )
    assert gallery.status_code == 201
    gallery_id = gallery.get_json()["data"]["view"]["id"]
    listed = client.post(
        base + "/views",
        json={"name": "Compact", "type": "list"},
        headers={"X-CSRF-Token": csrf},
    )
    assert listed.status_code == 201
    list_id = listed.get_json()["data"]["view"]["id"]
    board_html = client.get(f"{database_url}?view={board_id}").get_data(as_text=True)
    assert "db-board" in board_html and "Published (1)" in board_html and "Draft (1)" in board_html
    assert "data-board" in board_html and "data-board-column" in board_html
    assert "data-board-card" in board_html and "data-board-move" in board_html
    calendar_html = client.get(f"{database_url}?view={calendar_id}&month=2026-12").get_data(as_text=True)
    assert "db-calendar" in calendar_html and "December 2026" in calendar_html and "Bread" in calendar_html
    assert "data-calendar" in calendar_html and 'data-focus-date="2026-12-19"' in calendar_html
    assert 'data-calendar-date="2026-12-19"' in calendar_html
    calendar_default = client.get(f"{database_url}?view={calendar_id}").get_data(as_text=True)
    assert "December 2026" in calendar_default
    calendar_selected = client.get(
        f"{database_url}?view={calendar_id}&record={record_id}"
    ).get_data(as_text=True)
    assert 'data-focus-date="2026-12-18"' in calendar_selected
    gallery_html = client.get(f"{database_url}?view={gallery_id}").get_data(as_text=True)
    assert "db-gallery" in gallery_html and "Bread" in gallery_html
    list_html = client.get(f"{database_url}?view={list_id}").get_data(as_text=True)
    assert "db-record-list" in list_html and "Soup" in list_html

    side = client.get(f"{database_url}?view={default_view['id']}&record={record_id}").get_data(as_text=True)
    assert "db-peek" in side and "data-record-editor" in side
    assert "db-peek-backdrop" in side and 'data-peek-close' in side
    assert "has-peek" not in side
    assert 'data-open-full-page' in side
    assert 'aria-label="Open full page"' in side
    assert f"/a/databases/databases/{database_id}/records/{record_id}" in side
    center = client.get(f"{database_url}?view={gallery_id}&record={record_id}").get_data(as_text=True)
    assert "db-dialog-backdrop" in center and 'role="dialog"' in center
    full = client.get(f"{database_url}/records/{record_id}")
    assert full.status_code == 200
    full_html = full.get_data(as_text=True)
    assert 'data-open-mode="full"' in full_html and "Bread" in full_html
    assert 'data-open-full-page' not in full_html
    new_full = client.get(f"{database_url}/records/new")
    assert new_full.status_code == 200 and "New record" in new_full.get_data(as_text=True)

    # History and designer routes render real configuration screens.
    history = client.get(f"{database_url}/records/{record_id}/history")
    assert history.status_code == 200
    assert "1.1" in history.get_data(as_text=True)
    designer = client.get(f"{database_url}/design")
    assert designer.status_code == 200
    designer_html = designer.get_data(as_text=True)
    assert "data-designer" in designer_html
    assert "data-attribute-add-form" in designer_html
    assert "data-view-add-form" in designer_html
    assert "databases-designer.js" in designer_html
    script = (Path(polyglav_databases_app.__file__).parent / "static" / "databases-app.js").read_text()
    for marker in ("data-open-mode-choice", "data-filter-form", "data-sort-form", "patchView", "initRecordEditors", "initDatabaseHeader", "initDatabaseQuickForms", "initQuickPopoverPositioning", "initFieldManager", "initCalendarFocus", "initBoardMovement", "data-view-quick-form", "data-column-quick-form", "data-database-field", "data-record-delete", "group_field_required", "date_field_required", "data-field-visibility", "data-field-edit-form", "showToast", "data-board-card", "rightAligned"):
        assert marker in script
    assert "window.alert" not in script
    fields_script = (Path(polyglav_databases_app.__file__).parent / "static" / "databases-fields.js").read_text()
    for marker in ("attributePayload", "bindAttributeForm", "populateAttributeForm"):
        assert marker in fields_script
    designer_script = (Path(polyglav_databases_app.__file__).parent / "static" / "databases-designer.js").read_text()
    for marker in ("data-attribute-add-form", "data-view-add-form", "data-attribute-delete", "data-view-delete", "viewPayload"):
        assert marker in designer_script
    assert owner["id"] and database_id
