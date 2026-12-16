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


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def test_page_kind_management_screen_creates_and_updates_schemas(app, client, db, monkeypatch) -> None:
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
    screen = client.get("/a/pages/page-kinds")
    assert screen.status_code == 200
    html = screen.get_data(as_text=True)
    assert "No seeded" not in html
    assert "data-kind-form" in html
    assert "data-kind-field-template" in html
    assert "/packages/pages-app/static/pages-kinds.js" in html
    form_csrf = _csrf(html)
    created = client.post(
        "/a/pages/page-kinds",
        data={
            "_csrf": form_csrf,
            "key": "spec",
            "name": "Specification",
            "field_key": ["status", "version"],
            "field_label": ["Status", "Version"],
            "field_type": ["string", "number"],
            "field_required": ["1", "0"],
        },
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert "Page kind created." in created.get_data(as_text=True)
    with app.app_context():
        kind = next(item for item in pages.list_kinds(db, app_row["id"]) if item["key"] == "spec")
        assert kind["schema"]["fields"] == [
            {"key": "status", "label": "Status", "type": "string", "required": True},
            {"key": "version", "label": "Version", "type": "number", "required": False},
        ]
    updated = client.post(
        "/a/pages/page-kinds/spec",
        data={
            "_csrf": form_csrf,
            "name": "Spec v2",
            "field_key": ["status"],
            "field_label": ["State"],
            "field_type": ["string"],
            "field_required": ["1"],
        },
        follow_redirects=True,
    )
    assert updated.status_code == 200
    assert "Page kind updated." in updated.get_data(as_text=True)
    with app.app_context():
        kind = next(item for item in pages.list_kinds(db, app_row["id"]) if item["key"] == "spec")
        assert kind["name"] == "Spec v2"
        assert kind["schema"]["fields"][0]["label"] == "State"
    # The kind is selectable in page settings and invalid fields are rejected.
    page = client.post(
        f"/api/v1/apps/{app_row['id']}/pages",
        json={"title": "Spec page", "kind": "spec", "metadata": {"status": "draft"}},
        headers={"X-CSRF-Token": csrf},
    )
    assert page.status_code == 201
    settings_html = client.get(f"/a/pages/pages/{page.get_json()['data']['page']['id']}/settings").get_data(as_text=True)
    assert 'value="spec"' in settings_html
    bad = client.post(
        "/a/pages/page-kinds",
        data={
            "_csrf": form_csrf,
            "key": "Bad Key",
            "name": "Bad",
            "field_key": ["x"],
            "field_label": ["X"],
            "field_type": ["string"],
            "field_required": ["0"],
        },
        follow_redirects=True,
    )
    assert "Key is invalid" in bad.get_data(as_text=True) or "Kind key is invalid" in bad.get_data(as_text=True)
