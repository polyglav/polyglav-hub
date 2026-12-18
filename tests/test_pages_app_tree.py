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

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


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
        app_row = install_from_catalog(db, owner["id"], "pages")
    return app_row, owner


def test_pages_app_tree_create_nest_move_and_delete(app, client, db, monkeypatch) -> None:
    _setup(app, client, db, monkeypatch)
    tree_page = client.get("/a/pages/pages")
    assert tree_page.status_code == 200
    html = tree_page.get_data(as_text=True)
    assert "No pages yet" in html
    csrf = _csrf(html)
    created = client.post(
        "/a/pages/pages",
        data={"_csrf": csrf, "title": "Root <script>", "parent_id": ""},
        follow_redirects=False,
    )
    assert created.status_code == 302
    root_url = created.headers["Location"]
    root_id = root_url.rsplit("/", 1)[-1]
    created_child = client.post(
        "/a/pages/pages",
        data={"_csrf": csrf, "title": "Child", "parent_id": root_id},
        follow_redirects=False,
    )
    child_id = created_child.headers["Location"].rsplit("/", 1)[-1]
    listed = client.get("/a/pages/pages")
    text = listed.get_data(as_text=True)
    assert "Root &lt;script&gt;" in text
    assert "<script>" not in text
    assert "/a/pages/pages/" + child_id in text
    assert "data-kb-node" in text
    assert "Child" in text
    moved = client.post(
        f"/a/pages/pages/{child_id}/move",
        data={"_csrf": _csrf(text), "direction": "up"},
        follow_redirects=True,
    )
    assert moved.status_code == 200
    deleted = client.post(
        f"/a/pages/pages/{child_id}/delete",
        data={"_csrf": _csrf(text)},
        follow_redirects=True,
    )
    assert deleted.status_code == 200
    assert "Root" in deleted.get_data(as_text=True)
    # The deleted page is in app Trash.
    trash = client.get("/a/pages/trash")
    assert trash.status_code == 200
