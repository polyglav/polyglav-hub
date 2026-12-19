from __future__ import annotations

from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.auth import create_session
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions.catalog import (
    upsert_app_definition,
    upsert_module,
    upsert_package,
)
from polyglav_hub.extensions.manifest import validate_package_manifest
from polyglav_hub.extensions.runtime import load_extensions


def _register(client: FlaskClient, csrf: str, email: str):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "a long password",
            "display_name": "User",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["user"]


def _module_package(app: Flask, db) -> Path:
    root = Path(app.config["DATA_DIR"]) / "sample-module"
    (root / "static").mkdir(parents=True)
    (root / "static" / "hello.txt").write_text("hello static", encoding="utf-8")
    (root / "entry.py").write_text(
        "from flask import Blueprint\n"
        "bp = Blueprint('sample_route', __name__)\n"
        "@bp.get('/sample/ping')\n"
        "def ping():\n"
        "    return {'ok': True}\n"
        "def register(context):\n"
        "    context.add_blueprint(bp)\n",
        encoding="utf-8",
    )
    manifest = validate_package_manifest(
        {
            "key": "sample-module",
            "name": "Sample Module",
            "version": "1.0.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.11.0",
            "entry": "entry.py:register",
            "modules": [{"key": "sample", "name": "Sample", "version": "1.0.0"}],
        },
        source="local",
    )
    with transaction(db):
        upsert_package(db, manifest, str(root / "manifest.json"))
        upsert_module(db, manifest["modules"][0])
    return root


def test_module_blueprint_and_static_routes_guarded(
    app: Flask, client: FlaskClient, db
) -> None:
    _module_package(app, db)
    with app.app_context():
        load_extensions(app)
    assert client.get("/sample/ping").get_json() == {"ok": True}
    assert client.get("/packages/sample-module/static/hello.txt").status_code == 401
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    user = _register(client, csrf, "owner@example.com")
    assert user["email"] == "owner@example.com"
    static = client.get("/packages/sample-module/static/hello.txt")
    assert static.status_code == 200
    assert static.data == b"hello static"
    assert client.get("/packages/sample-module/static/../manifest.json").status_code == 404
    with transaction(db):
        db.execute("UPDATE modules SET enabled = 0 WHERE key = 'sample'")
    assert client.get("/sample/ping").status_code == 404
    assert client.get("/packages/sample-module/static/hello.txt").status_code == 404
    with transaction(db):
        db.execute("UPDATE modules SET enabled = 1 WHERE key = 'sample'")
        db.execute("UPDATE packages SET enabled = 0 WHERE key = 'sample-module'")
    assert client.get("/sample/ping").status_code == 404
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 1 WHERE key = 'sample-module'")
    assert client.get("/sample/ping").status_code == 200


def test_app_package_routes_require_installed_app_and_membership(
    app: Flask, client: FlaskClient, db
) -> None:
    root = Path(app.config["DATA_DIR"]) / "sample-app"
    (root / "static").mkdir(parents=True)
    (root / "static" / "app.css").write_text("body{}", encoding="utf-8")
    (root / "entry.py").write_text(
        "from flask import Blueprint\n"
        "bp = Blueprint('sample_app_route', __name__)\n"
        "@bp.get('/a/<slug>/sample-app/ping')\n"
        "def ping(slug):\n"
        "    return {'app': True}\n"
        "def register(context):\n"
        "    context.add_blueprint(bp)\n",
        encoding="utf-8",
    )
    manifest = validate_package_manifest(
        {
            "key": "sample-app",
            "name": "Sample App",
            "version": "1.0.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.11.0",
            "entry": "entry.py:register",
            "apps": [
                {
                    "key": "sample",
                    "slug": "sample",
                    "name": "Sample",
                    "version": "1.0.0",
                    "join_policy": "invite_only",
                }
            ],
        },
        source="local",
    )
    with transaction(db):
        upsert_package(db, manifest, str(root / "manifest.json"))
        upsert_app_definition(db, manifest["apps"][0])
    with app.app_context():
        load_extensions(app)
    assert client.get("/a/sample/sample-app/ping").status_code == 404
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    owner = _register(client, csrf, "owner@example.com")
    with transaction(db):
        installed = install_app(db, owner["id"], manifest["apps"][0])
        outsider = create_user(db, "outsider@example.com", "Outsider", "a long password")
        outsider_installed = install_app(
            db,
            outsider["id"],
            {
                "key": "other",
                "name": "Other",
                "slug": "other",
                "join_policy": "open",
            },
        )
    assert client.get("/a/sample/sample-app/ping").status_code == 200
    assert client.get("/a/sample/packages/sample-app/static/app.css").status_code == 200
    assert client.get("/a/other/packages/sample-app/static/app.css").status_code == 403
    other = app.test_client()
    other_csrf = other.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    _register(other, other_csrf, "other@example.com")
    # An outsider cannot fetch assets for an app they do not belong to.
    _session, outsider_token = create_session(db, outsider["id"])
    other.set_cookie(app.config["AUTH_COOKIE_NAME"], outsider_token)
    denied = other.get("/a/sample/packages/sample-app/static/app.css")
    assert denied.status_code == 403
    wrong_package = other.get("/a/other/packages/sample-app/static/app.css")
    assert wrong_package.status_code == 404
    assert installed["slug"] == "sample"
    assert outsider_installed["slug"] == "other"
