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
from polyglav_pages import revisions, services as pages

FIXTURE_PACKAGES = Path("tests") / "fixtures" / "packages"


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def test_backlinks_history_and_settings_screens(app, client, db, monkeypatch) -> None:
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
        source = pages.create_page(db, app_row["id"], owner["id"], "Source")
        target = pages.create_page(db, app_row["id"], owner["id"], "Target")
        blocks.create_block(
            db, app_row["id"], "pages.page", source["id"], owner["id"], "page_link", "",
            properties={"page_id": target["id"]},
        )
        first = revisions.snapshot_page(db, app_row["id"], target["id"], owner["id"], "edit", coalesce=False)
        pages.update_page(db, app_row["id"], target["id"], title="Old title")
    backlinks = client.get(f"/a/pages/pages/{target['id']}/backlinks")
    assert backlinks.status_code == 200
    assert "Source" in backlinks.get_data(as_text=True)
    history = client.get(f"/a/pages/pages/{target['id']}/history")
    history_html = history.get_data(as_text=True)
    assert history.status_code == 200
    assert "1.1" in history_html
    assert f"data-revision-id=\"{first['id']}\"" in history_html
    assert "Initial version" in history_html or "Title:" in history_html
    assert "View version" in history_html and "Mark major" in history_html
    restore_csrf = _csrf(history_html)
    marked = client.post(
        f"/a/pages/pages/{target['id']}/history/mark-major",
        data={"_csrf": restore_csrf, "label": "Launch"},
        follow_redirects=True,
    )
    assert marked.status_code == 200
    assert "Version marked major." in marked.get_data(as_text=True)
    latest_row = db.execute(
        "SELECT id, kind, label FROM revisions WHERE app_id = ? AND target_type = 'pages.page' AND target_id = ? ORDER BY revision_number DESC LIMIT 1",
        (app_row["id"], target["id"]),
    ).fetchone()
    assert latest_row["kind"] == "major" and latest_row["label"] == "Launch"
    version_page = client.get(
        f"/a/pages/pages/{target['id']}/history/version/{latest_row['id']}"
    ).get_data(as_text=True)
    assert "Version 2.0" in version_page and "Major" in version_page and "Launch" in version_page
    assert "Changes" in version_page and "Back to history" in version_page
    assert f"action=\"/a/pages/pages/{target['id']}/history/{first['id']}/restore\"" in history_html
    restored = client.post(
        f"/a/pages/pages/{target['id']}/history/{first['id']}/restore",
        data={"_csrf": restore_csrf},
        follow_redirects=True,
    )
    assert restored.status_code == 200
    assert "Page restored." in restored.get_data(as_text=True)
    with app.app_context():
        assert pages.require_page(db, app_row["id"], target["id"])["title"] == "Target"
    settings = client.get(f"/a/pages/pages/{target['id']}/settings")
    settings_html = settings.get_data(as_text=True)
    assert settings.status_code == 200
    assert "pages-sidebar" in settings_html and "Source" in settings_html
    assert 'id="app-nav"' not in settings_html
    assert "pages-sidebar" in client.get("/a/pages/settings").get_data(as_text=True)
    assert "pages-sidebar" in client.get("/a/pages/search?q=Source").get_data(as_text=True)
    assert "pages-sidebar" in client.get("/a/pages/notifications").get_data(as_text=True)
    assert 'id="app-nav"' not in client.get("/a/pages/notifications").get_data(as_text=True)
    assert "Delete page" in settings_html
    assert 'name="metadata"' in settings_html
    settings_csrf = _csrf(settings_html)
    saved = client.post(
        f"/a/pages/pages/{target['id']}/settings",
        data={
            "_csrf": settings_csrf,
            "title": "Settings title",
            "icon": "star",
            "parent_id": source["id"],
            "position": "1",
            "kind": "document",
            "metadata": '{"status": "ready"}',
        },
        follow_redirects=True,
    )
    assert saved.status_code == 200
    assert "Page settings saved." in saved.get_data(as_text=True)
    with app.app_context():
        updated = pages.require_page(db, app_row["id"], target["id"])
        assert updated["title"] == "Settings title"
        assert updated["parent_id"] == source["id"]
        assert updated["icon"] == "star"
