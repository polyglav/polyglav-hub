from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

import polyglav_blocks
import polyglav_pages
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.portability import export_app_archive
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"
CONSUMER_APP = Path(__file__).parent / "fixtures" / "module-consumer"


def _bootstrap(app: Flask, db, monkeypatch) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    result = sync_catalog(
        db,
        [
            str(FIXTURE_PACKAGES),
            str(CONSUMER_APP),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
        ],
        kernel_version="0.8.0",
    )
    assert result["errors"] == []
    with app.app_context():
        load_extensions(app)


def test_module_apis_require_declared_app_dependencies(
    app: Flask, client: FlaskClient, db, monkeypatch
) -> None:
    _bootstrap(app, db, monkeypatch)
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    owner = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["user"]
    with transaction(db):
        plain = install_from_catalog(db, owner["id"], "sample-app")
        consumer = install_from_catalog(db, owner["id"], "module-consumer-app")
    plain_base = f"/api/v1/apps/{plain['id']}"
    consumer_base = f"/api/v1/apps/{consumer['id']}"
    assert client.get(plain_base + "/block-types").status_code == 404
    assert client.get(plain_base + "/pages").status_code == 404
    assert client.get(consumer_base + "/block-types").status_code == 200
    assert client.get(consumer_base + "/pages").status_code == 200
    created = client.post(
        consumer_base + "/pages",
        json={"title": "Consumer page"},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201


def test_export_handlers_are_scoped_to_app_module_dependencies(
    app: Flask, db, monkeypatch
) -> None:
    _bootstrap(app, db, monkeypatch)
    with transaction(db):
        owner = create_user(db, "hook@example.com", "Hook Owner", "a long password")
        plain = install_from_catalog(db, owner["id"], "sample-app")
        consumer = install_from_catalog(db, owner["id"], "module-consumer-app")
    with app.app_context():
        plain_archive = export_app_archive(db, plain["id"], data_dir=app.config["DATA_DIR"])
        consumer_archive = export_app_archive(
            db, consumer["id"], data_dir=app.config["DATA_DIR"]
        )
    with zipfile.ZipFile(io.BytesIO(plain_archive)) as bundle:
        plain_data = json.loads(bundle.read("data.json"))
    with zipfile.ZipFile(io.BytesIO(consumer_archive)) as bundle:
        consumer_data = json.loads(bundle.read("data.json"))
    assert "pages.data" not in plain_data["extensions"]
    assert "pages.data" in consumer_data["extensions"]
