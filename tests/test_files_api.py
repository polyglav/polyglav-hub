from __future__ import annotations

import io
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app


def _setup(app: Flask, client: FlaskClient, csrf: str, db):
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    )
    assert registered.status_code == 201
    owner_id = registered.get_json()["data"]["user"]["id"]
    with transaction(db):
        app_one = install_app(db, owner_id, {"key": "pages", "name": "Pages", "slug": "pages"})
        app_two = install_app(db, owner_id, {"key": "databases", "name": "Databases", "slug": "databases"})
    return owner_id, app_one, app_two


def _upload(client: FlaskClient, app_id: str, csrf: str, name="note.txt", content=b"hello", mimetype="text/plain"):
    return client.post(
        f"/api/v1/apps/{app_id}/files",
        data={"file": (io.BytesIO(content), name, mimetype)},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )


def test_upload_list_download_delete_and_metadata(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    owner_id, app_one, app_two = _setup(app, client, csrf, db)
    missing = client.post(f"/api/v1/apps/{app_one['id']}/files", data={}, headers={"X-CSRF-Token": csrf}, content_type="multipart/form-data")
    assert missing.status_code == 422
    uploaded = _upload(client, app_one["id"], csrf)
    assert uploaded.status_code == 201
    record = uploaded.get_json()["data"]["file"]
    assert record["filename"] == "note.txt"
    assert record["content_type"] == "text/plain"
    assert record["size_bytes"] == 5
    assert "storage_path" not in record
    assert record["sha256"]
    path = Path(app.config["DATA_DIR"]) / "files" / app_one["id"] / record["id"]
    assert path.read_bytes() == b"hello"
    listed = client.get(f"/api/v1/apps/{app_one['id']}/files")
    assert [item["id"] for item in listed.get_json()["data"]["files"]] == [record["id"]]
    downloaded = client.get(f"/api/v1/apps/{app_one['id']}/files/{record['id']}")
    assert downloaded.status_code == 200
    assert downloaded.data == b"hello"
    assert downloaded.mimetype == "text/plain"
    assert "filename*=UTF-8''note.txt" in downloaded.headers["Content-Disposition"]
    assert client.get(f"/api/v1/apps/{app_two['id']}/files/{record['id']}").status_code == 404
    assert client.delete(f"/api/v1/apps/{app_two['id']}/files/{record['id']}", headers={"X-CSRF-Token": csrf}).status_code == 404
    deleted = client.delete(f"/api/v1/apps/{app_one['id']}/files/{record['id']}", headers={"X-CSRF-Token": csrf})
    assert deleted.status_code == 200
    assert client.get(f"/api/v1/apps/{app_one['id']}/files").get_json()["data"]["files"] == []
    assert client.get(f"/api/v1/apps/{app_one['id']}/files/{record['id']}").status_code == 404
    actions = [row["action"] for row in db.execute("SELECT action FROM audit_log ORDER BY rowid").fetchall()]
    assert actions[-2:] == ["file.uploaded", "file.deleted"]


def test_file_validation_size_and_permissions(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    owner_id, app_one, app_two = _setup(app, client, csrf, db)
    assert _upload(client, app_one["id"], csrf, name="", content=b"x").status_code == 422
    assert _upload(client, app_one["id"], csrf, name="..", content=b"x").status_code == 422
    assert _upload(client, app_one["id"], csrf, name="bad\nname", content=b"x").status_code == 422
    assert _upload(client, app_one["id"], csrf, name="bad/name", content=b"x").status_code == 422
    assert _upload(client, app_one["id"], csrf, name="x", content=b"").status_code == 422
    bad_type = _upload(client, app_one["id"], csrf, mimetype="invalid")
    assert bad_type.status_code == 422
    app.config["MAX_UPLOAD_BYTES"] = 4
    assert _upload(client, app_one["id"], csrf, content=b"12345").status_code == 413
    app.config["MAX_UPLOAD_BYTES"] = 1024
    outsider = app.test_client()
    outsider_reg = outsider.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    outsider.post(
        "/api/v1/auth/register",
        json={"email": "out@example.com", "password": "a long password", "display_name": "Out"},
        headers={"X-CSRF-Token": outsider_reg},
    )
    assert outsider.get(f"/api/v1/apps/{app_one['id']}/files").status_code == 403
    assert _upload(outsider, app_one["id"], outsider_reg).status_code == 403
    assert app.test_client().get(f"/api/v1/apps/{app_one['id']}/files").status_code == 401
