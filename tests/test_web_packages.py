from __future__ import annotations

import re
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def test_package_screen_is_read_only_and_reports_health(
    app: Flask, client: FlaskClient, db, monkeypatch
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    sync_catalog(db, [str(FIXTURE_PACKAGES)], kernel_version="0.4.0")
    token = _csrf(client.get("/register").get_data(as_text=True))
    client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner",
            "email": "owner@example.com",
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )
    token = _csrf(client.get("/apps/catalog").get_data(as_text=True))
    client.post("/apps/catalog/sample-app/install", data={"_csrf": token})
    page = client.get("/a/sample-app/packages")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Read-only dependency and health information" in html
    assert "Healthy" in html
    assert "Sample App Package" in html
    assert ">sample<" in html
    assert "&gt;=1.0.0,&lt;2.0.0" in html or ">=1.0.0,<2.0.0" in html
    assert "manifest_path" not in html
    assert "sample-app-pkg/static" not in html
    assert 'action="/api/v1/extensions' not in html
    assert "Enable module" not in html
    assert "Disable module" not in html
    assert 'type="checkbox"' not in html
    with transaction(db):
        db.execute("UPDATE modules SET enabled = 0 WHERE key = 'sample'")
    degraded = client.get("/a/sample-app/packages").get_data(as_text=True)
    assert "Needs attention" in degraded
    assert "Required module sample is disabled" in degraded
    other = app.test_client()
    token = _csrf(other.get("/register").get_data(as_text=True))
    other.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Out",
            "email": "out@example.com",
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )
    assert other.get("/a/sample-app/packages").status_code == 403
