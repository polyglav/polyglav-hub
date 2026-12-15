from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub import cli
from polyglav_hub.db import transaction
from polyglav_hub.domain.access_requests import request_app_access
from polyglav_hub.domain.app_settings import get_app_settings, set_app_settings
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.comments import create_comment
from polyglav_hub.domain.files import get_file, store_file
from polyglav_hub.domain.portability import export_app_archive, import_app_archive
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.context import ExtensionContext
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _remove_app(db, app_id: str) -> None:
    db.execute(
        "DELETE FROM comment_attachments WHERE comment_id IN (SELECT id FROM comments WHERE app_id = ?)",
        (app_id,),
    )
    db.execute(
        "DELETE FROM comment_mentions WHERE comment_id IN (SELECT id FROM comments WHERE app_id = ?)",
        (app_id,),
    )
    for table in (
        "comments",
        "revisions",
        "trash_entries",
        "notifications",
        "app_visibility",
        "app_settings",
        "app_access_requests",
        "invitations",
        "files",
        "search_documents",
        "memberships",
    ):
        db.execute(f"DELETE FROM {table} WHERE app_id = ?", (app_id,))
    db.execute("DELETE FROM extension_dependencies WHERE owner_kind = 'app' AND owner_key = ?", (app_id,))
    db.execute("DELETE FROM search_fts WHERE app_id = ?", (app_id,))
    db.execute("DELETE FROM apps WHERE id = ?", (app_id,))


def _setup(app: Flask, client: FlaskClient, csrf: str, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(db, [str(FIXTURE_PACKAGES)], kernel_version="0.5.0")["errors"] == []
    owner = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["user"]
    with transaction(db):
        member = create_user(db, "member@example.com", "Member", "a long password")
        other = create_user(db, "other@example.com", "Other", "a long password")
        app_row = install_from_catalog(db, owner["id"], "sample-app")
        db.execute("UPDATE apps SET join_policy = 'invite_only' WHERE id = ?", (app_row["id"],))
        app_row = dict(db.execute("SELECT * FROM apps WHERE id = ?", (app_row["id"],)).fetchone())
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_row["id"], member["id"]),
        )
        set_app_settings(db, app_row["id"], {"greeting": "Imported hello"}, actor_id=owner["id"])
        stored = store_file(
            db, app_row["id"], owner["id"], "note.txt", "text/plain", b"portable content",
            data_dir=app.config["DATA_DIR"], max_bytes=1000,
        )
        request = request_app_access(db, app_row["id"], other["id"], "Restore my access")
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    context = ExtensionContext(registry, "sample-app-pkg")
    context.add_comment_target(
        {
            "key": "sample.comment",
            "exists": lambda connection, app_id, target_id: True,
            "can_access": lambda connection, app_id, target_id, user_id: True,
            "validate_anchor": lambda connection, app_id, target_id, anchor: anchor,
            "title": lambda connection, app_id, target_id: "Target",
            "url": lambda connection, app_id, target_id: "/target",
        }
    )
    captured = {}

    def import_hook(connection, app_id, data, file_ids):
        captured["file_ids"] = dict(file_ids)
        captured["payload"] = data
        new_entity = "new-entity-id"
        captured["new_entity"] = new_entity
        return {"sample.comment": {"old-entity-id": new_entity}}

    context.add_export_handler(
        {
            "key": "sample.entities",
            "export": lambda connection, app_id: {
                "items": [{"id": "old-entity-id", "file_id": stored["id"]}]
            },
            "import_": import_hook,
        }
    )
    with app.app_context(), transaction(db):
        create_comment(
            db,
            app_row["id"],
            owner["id"],
            "sample.comment",
            "old-entity-id",
            "Thread body",
            anchor={"entity_id": "old-entity-id"},
            attachment_ids=[stored["id"]],
        )
        db.execute(
            """
            INSERT INTO revisions (id, app_id, target_type, target_id, revision_number, data_json, actor_id, reason, created_at)
            VALUES ('old-revision', ?, 'sample.comment', 'old-entity-id', 1, ?, ?, 'initial', '2026-01-01T00:00:00+00:00')
            """,
            (app_row["id"], json.dumps({"entity_id": "old-entity-id"}), owner["id"]),
        )
        db.execute(
            "INSERT INTO app_visibility (app_id, user_id, visible, updated_at) VALUES (?, ?, 0, 'now')",
            (app_row["id"], other["id"]),
        )
    with app.app_context():
        archive = export_app_archive(db, app_row["id"], data_dir=app.config["DATA_DIR"])
    return owner, member, other, app_row, stored, request, registry, archive, captured


def _rewrite(archive: bytes, *, manifest=None, data=None, extra=None, remove=None) -> bytes:
    source = zipfile.ZipFile(io.BytesIO(archive))
    output = io.BytesIO()
    with source, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            if remove and name in remove:
                continue
            payload = source.read(name)
            if name == "manifest.json" and manifest is not None:
                current = json.loads(payload)
                current.update(manifest)
                payload = json.dumps(current).encode()
            if name == "data.json" and data is not None:
                current = json.loads(payload)
                data(current)
                payload = json.dumps(current).encode()
            target.writestr(name, payload)
        for name, payload in (extra or {}).items():
            target.writestr(name, payload)
    return output.getvalue()


def test_import_roundtrip_remapping_files_hooks_and_isolation(
    app: Flask, client: FlaskClient, csrf: str, db, monkeypatch
) -> None:
    owner, member, other, app_row, stored, request, registry, archive, captured = _setup(
        app, client, csrf, db, monkeypatch
    )
    with transaction(db):
        _remove_app(db, app_row["id"])
    with app.app_context(), transaction(db):
        result = import_app_archive(
            db,
            archive,
            owner_id=owner["id"],
            data_dir=app.config["DATA_DIR"],
        )
    new_app = result["app"]
    assert new_app["id"] != app_row["id"]
    assert new_app["slug"] == "sample-app"
    assert new_app["definition_version"] == "2.0.0"
    assert result["files"] == 1
    assert result["comments"] == 1
    assert result["revisions"] == 1
    assert captured["payload"]["items"][0]["id"] == "old-entity-id"
    assert stored["id"] in captured["file_ids"]
    new_file_id = captured["file_ids"][stored["id"]]
    file_row = get_file(db, new_file_id)
    assert file_row is not None and file_row["app_id"] == new_app["id"]
    assert Path(app.config["DATA_DIR"], "files", file_row["storage_path"]).read_bytes() == b"portable content"
    assert get_app_settings(db, new_app["id"])[0]["greeting"] == "Imported hello"
    member_row = db.execute(
        "SELECT role FROM memberships WHERE app_id = ? AND user_id = ?", (new_app["id"], member["id"])
    ).fetchone()
    assert member_row["role"] == "member"
    request_row = db.execute(
        "SELECT status, message FROM app_access_requests WHERE app_id = ? AND user_id = ?",
        (new_app["id"], other["id"]),
    ).fetchone()
    assert (request_row["status"], request_row["message"]) == ("pending", "Restore my access")
    visibility = db.execute(
        "SELECT visible FROM app_visibility WHERE app_id = ? AND user_id = ?", (new_app["id"], other["id"])
    ).fetchone()
    assert visibility["visible"] == 0
    comment = db.execute("SELECT * FROM comments WHERE app_id = ?", (new_app["id"],)).fetchone()
    assert comment["target_id"] == captured["new_entity"]
    assert json.loads(comment["anchor_json"])["entity_id"] == captured["new_entity"]
    attachment = db.execute(
        "SELECT file_id FROM comment_attachments WHERE comment_id = ?", (comment["id"],)
    ).fetchone()
    assert attachment["file_id"] == new_file_id
    revision = db.execute("SELECT * FROM revisions WHERE app_id = ?", (new_app["id"],)).fetchone()
    assert revision["target_id"] == captured["new_entity"]
    assert json.loads(revision["data_json"])["entity_id"] == captured["new_entity"]
    assert db.execute("SELECT COUNT(*) FROM search_documents WHERE app_id = ?", (new_app["id"],)).fetchone()[0] >= 1
    # Importing again is rejected because the definition is installed.
    with pytest.raises(ApiError) as error:
        with app.app_context(), transaction(db):
            import_app_archive(db, archive, owner_id=owner["id"], data_dir=app.config["DATA_DIR"])
    assert error.value.status == 409
    assert error.value.details["field"] == "definition_key"


def test_import_rejects_bad_archives_and_version_mismatch(
    app: Flask, client: FlaskClient, csrf: str, db, monkeypatch
) -> None:
    owner, member, other, app_row, stored, request, registry, archive, captured = _setup(
        app, client, csrf, db, monkeypatch
    )
    with pytest.raises(ApiError) as error:
        with app.app_context(), transaction(db):
            import_app_archive(db, archive, owner_id=owner["id"], data_dir=app.config["DATA_DIR"])
    assert error.value.status == 409  # already installed before other checks
    with transaction(db):
        _remove_app(db, app_row["id"])
    wrong_version = _rewrite(archive, manifest={"definition_version": "9.9.9"})
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError) as error:
            import_app_archive(db, wrong_version, owner_id=owner["id"], data_dir=app.config["DATA_DIR"])
    assert error.value.details["field"] == "definition_version"
    traversal = _rewrite(archive, extra={"../evil.txt": b"x"})
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError) as error:
            import_app_archive(db, traversal, owner_id=owner["id"], data_dir=app.config["DATA_DIR"])
    assert error.value.status == 422
    missing = _rewrite(archive, remove={f"files/{stored['id']}"})
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError) as error:
            import_app_archive(db, missing, owner_id=owner["id"], data_dir=app.config["DATA_DIR"])
    assert error.value.status == 422
    extra = _rewrite(archive, extra={"other.txt": b"x"})
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError) as error:
            import_app_archive(db, extra, owner_id=owner["id"], data_dir=app.config["DATA_DIR"])
    assert error.value.status == 422

    def tamper(current):
        current["files"][0]["sha256"] = "0" * 64

    bad_hash = _rewrite(archive, data=tamper)
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError) as error:
            import_app_archive(db, bad_hash, owner_id=owner["id"], data_dir=app.config["DATA_DIR"])
    assert error.value.status == 422
    assert db.execute("SELECT COUNT(*) FROM apps WHERE definition_key = 'sample-app'").fetchone()[0] == 0


def test_import_api_web_and_cli(
    app: Flask, client: FlaskClient, csrf: str, db, monkeypatch, tmp_path: Path
) -> None:
    owner, member, other, app_row, stored, request, registry, archive, captured = _setup(
        app, client, csrf, db, monkeypatch
    )
    with transaction(db):
        _remove_app(db, app_row["id"])
    # API import restores the app and returns 201.
    response = client.post(
        "/api/v1/apps/import",
        data={"file": (io.BytesIO(archive), "app.zip")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert response.status_code == 201
    assert response.get_json()["data"]["app"]["slug"] == "sample-app"
    assert captured["file_ids"]
    installed_id = response.get_json()["data"]["app"]["id"]
    assert db.execute("SELECT COUNT(*) FROM apps WHERE id = ?", (installed_id,)).fetchone()[0] == 1
    # Duplicate conflict through API.
    duplicate = client.post(
        "/api/v1/apps/import",
        data={"file": (io.BytesIO(archive), "app.zip")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert duplicate.status_code == 409
    assert "Import archive" in client.get("/apps").get_data(as_text=True)
    assert client.get("/apps/import").status_code == 200
    # Web import after removing the instance.
    with transaction(db):
        _remove_app(db, installed_id)
    page = client.get("/apps/import")
    token = __import__("re").search(r'name="_csrf" value="([^"]+)"', page.get_data(as_text=True)).group(1)
    web_import = client.post(
        "/apps/import",
        data={"file": (io.BytesIO(archive), "app.zip"), "_csrf": token},
        content_type="multipart/form-data",
        follow_redirects=False,
    )
    assert web_import.status_code == 302
    assert web_import.headers["Location"].endswith("/a/sample-app")
    web_id = db.execute("SELECT id FROM apps WHERE definition_key = 'sample-app'").fetchone()["id"]
    with transaction(db):
        _remove_app(db, web_id)
    config = tmp_path / "config.toml"
    config.write_text(
        f'data_dir = "{app.config["DATA_DIR"]}"\ndatabase = "{app.config["DATABASE"]}"\n',
        encoding="utf-8",
    )
    path = tmp_path / "archive.zip"
    path.write_bytes(archive)
    monkeypatch.setenv("POLYGLAV_HUB_CONFIG", str(config))
    import polyglav_hub.app as app_module

    monkeypatch.setattr(app_module, "create_app", lambda config: app)
    assert cli.main(["import", str(path), "--owner", "owner@example.com"]) == 0
    assert db.execute("SELECT COUNT(*) FROM apps WHERE definition_key = 'sample-app'").fetchone()[0] == 1
