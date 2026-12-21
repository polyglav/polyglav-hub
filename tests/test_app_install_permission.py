from __future__ import annotations

import json

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.sync import sync_catalog
from tests.test_web_apps import _seed_packages


def _register(app: Flask, email: str) -> FlaskClient:
    client = app.test_client()
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a long password", "display_name": "User"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    response.get_json()["data"]["user"]
    client._csrf = csrf  # type: ignore[attr-defined]
    return client


def test_installation_requires_permission(
    app: Flask, db, tmp_path, monkeypatch
) -> None:
    _seed_packages(db, tmp_path, monkeypatch)
    admin = _register(app, "admin@example.com")
    member = _register(app, "member@example.com")
    assert admin.post(
        "/api/v1/app-definitions/pages/install",
        headers={"X-CSRF-Token": admin._csrf},  # type: ignore[attr-defined]
    ).status_code == 201
    denied = member.post(
        "/api/v1/app-definitions/pages/install",
        headers={"X-CSRF-Token": member._csrf},  # type: ignore[attr-defined]
    )
    assert denied.status_code == 403
    index = member.get("/apps").get_data(as_text=True)
    assert 'href="/apps/catalog"' not in index
    catalog = member.get("/apps/catalog").get_data(as_text=True)
    assert 'action="/apps/catalog/' not in catalog
    page = member.get("/apps/catalog")
    assert page.status_code == 200
