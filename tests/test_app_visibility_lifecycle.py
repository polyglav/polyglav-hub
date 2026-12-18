from __future__ import annotations

from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.app_settings import set_app_settings
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions.catalog import (
    get_app_definition,
    upsert_app_definition,
    upsert_module,
    upsert_package,
)
from polyglav_hub.extensions.dependencies import dependency_map
from polyglav_hub.extensions.manifest import validate_package_manifest


def _seed_packages(db, tmp_path: Path) -> None:
    root = tmp_path / "packages"
    blocks_dir = root / "blocks"
    blocks_dir.mkdir(parents=True)
    blocks = validate_package_manifest(
        {
            "key": "blocks",
            "name": "Blocks",
            "version": "1.0.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.10.0",
            "entry": "entry.py:register",
            "modules": [{"key": "blocks", "name": "Blocks", "version": "1.0.0"}],
        },
        source="local",
    )
    app_dir = root / "pages-app"
    app_dir.mkdir(parents=True)
    app_manifest = validate_package_manifest(
        {
            "key": "pages-app",
            "name": "Pages App",
            "version": "2.0.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.10.0",
            "entry": "entry.py:register",
            "apps": [
                {
                    "key": "pages",
                    "name": "Pages",
                    "slug": "pages",
                    "version": "2.0.0",
                    "join_policy": "open",
                    "depends_on": {"blocks": ">=1.0.0,<2.0.0"},
                    "settings": {"show_backlinks": {"type": "boolean", "default": True}},
                }
            ],
        },
        source="local",
    )
    with transaction(db):
        upsert_package(db, blocks, str(blocks_dir / "manifest.json"))
        upsert_module(db, blocks["modules"][0])
        upsert_package(db, app_manifest, str(app_dir / "manifest.json"))
        upsert_app_definition(db, app_manifest["apps"][0])


def _owner_and_app(app: Flask, client: FlaskClient, csrf: str, db, tmp_path: Path):
    _seed_packages(db, tmp_path)
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": "a long password",
            "display_name": "Owner",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert registered.status_code == 201
    owner = registered.get_json()["data"]["user"]
    with transaction(db):
        app_data = install_from_catalog(db, owner["id"], "pages")
        set_app_settings(db, app_data["id"], {"show_backlinks": False}, actor_id=owner["id"])
    return owner, app_data


def _login(app: Flask, email: str) -> tuple[FlaskClient, str]:
    client = app.test_client()
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "a long password"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    return client, csrf


def test_visibility_enforced_in_lists_and_direct_access(
    app: Flask, client: FlaskClient, csrf: str, db, tmp_path: Path
) -> None:
    owner, app_data = _owner_and_app(app, client, csrf, db, tmp_path)
    with transaction(db):
        member = create_user(db, "member@example.com", "Member", "a long password")
        outsider = create_user(db, "outsider@example.com", "Outsider", "a long password")
        db.execute(
            """
            INSERT INTO memberships (app_id, user_id, role, created_at, updated_at)
            VALUES (?, ?, 'member', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')
            """,
            (app_data["id"], member["id"]),
        )
    member_client, _member_csrf = _login(app, "member@example.com")
    outsider_client, _outsider_csrf = _login(app, "outsider@example.com")
    assert member_client.get(f"/api/v1/apps/{app_data['id']}").status_code == 200
    assert client.get("/api/v1/apps").get_json()["data"]["apps"][0]["id"] == app_data["id"]
    assert [item["id"] for item in member_client.get("/api/v1/apps").get_json()["data"]["apps"]] == [
        app_data["id"]
    ]
    outsider_list = outsider_client.get("/api/v1/apps").get_json()["data"]
    assert outsider_list["apps"] == []
    assert [item["id"] for item in outsider_list["unavailable_apps"]] == [app_data["id"]]
    hidden = client.put(
        f"/api/v1/apps/{app_data['id']}/visibility/{member['id']}",
        json={"visible": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert hidden.status_code == 200
    assert hidden.get_json()["data"]["visible"] is False
    assert member_client.get("/api/v1/apps").get_json()["data"]["apps"] == []
    assert member_client.get(f"/api/v1/apps/{app_data['id']}").status_code == 404
    assert member_client.get(f"/api/v1/apps/{app_data['id']}/settings").status_code == 404
    assert client.get(f"/api/v1/apps/{app_data['id']}").status_code == 200
    hidden_out = client.put(
        f"/api/v1/apps/{app_data['id']}/visibility/{outsider['id']}",
        json={"visible": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert hidden_out.status_code == 200
    assert outsider_client.get("/api/v1/apps").get_json()["data"]["unavailable_apps"] == []
    restored = client.put(
        f"/api/v1/apps/{app_data['id']}/visibility/{member['id']}",
        json={"visible": True},
        headers={"X-CSRF-Token": csrf},
    )
    assert restored.status_code == 200
    assert member_client.get(f"/api/v1/apps/{app_data['id']}").status_code == 200
    invalid = client.put(
        f"/api/v1/apps/{app_data['id']}/visibility/{member['id']}",
        json={"visible": "no"},
        headers={"X-CSRF-Token": csrf},
    )
    assert invalid.status_code == 422
    missing = client.put(
        f"/api/v1/apps/{app_data['id']}/visibility/missing-user",
        json={"visible": False},
        headers={"X-CSRF-Token": csrf},
    )
    assert missing.status_code == 404
    denied = member_client.put(
        f"/api/v1/apps/{app_data['id']}/visibility/{outsider['id']}",
        json={"visible": True},
        headers={"X-CSRF-Token": _member_csrf},
    )
    assert denied.status_code == 403
    audit = [
        row["action"]
        for row in db.execute("SELECT action FROM audit_log ORDER BY rowid").fetchall()
    ]
    assert audit.count("app.visibility_updated") == 3
    assert owner["email"] == "owner@example.com"


def test_app_disable_and_enable_preserve_data_and_memberships(
    app: Flask, client: FlaskClient, csrf: str, db, tmp_path: Path
) -> None:
    owner, app_data = _owner_and_app(app, client, csrf, db, tmp_path)
    with transaction(db):
        member = create_user(db, "member@example.com", "Member", "a long password")
        outsider = create_user(db, "outsider@example.com", "Outsider", "a long password")
        db.execute(
            """
            INSERT INTO memberships (app_id, user_id, role, created_at, updated_at)
            VALUES (?, ?, 'member', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')
            """,
            (app_data["id"], member["id"]),
        )
    member_client, member_csrf = _login(app, "member@example.com")
    outsider_client, outsider_csrf = _login(app, "outsider@example.com")
    assert member_client.get(f"/api/v1/apps/{app_data['id']}").status_code == 200
    disabled = client.post(
        f"/api/v1/apps/{app_data['id']}/disable",
        headers={"X-CSRF-Token": csrf},
    )
    assert disabled.status_code == 200
    assert disabled.get_json()["data"]["app"]["disabled"] is True
    assert client.get(f"/api/v1/apps/{app_data['id']}").status_code == 404
    assert client.get("/api/v1/apps").get_json()["data"]["apps"] == []
    assert member_client.get(f"/api/v1/apps/{app_data['id']}").status_code == 404
    assert member_client.get("/api/v1/apps").get_json()["data"]["apps"] == []
    assert outsider_client.get("/api/v1/apps").get_json()["data"]["unavailable_apps"] == []
    assert outsider_client.post(
        f"/api/v1/apps/{app_data['id']}/join",
        headers={"X-CSRF-Token": outsider_csrf},
    ).status_code == 404
    assert outsider_client.post(
        f"/api/v1/apps/{app_data['id']}/enable",
        headers={"X-CSRF-Token": outsider_csrf},
    ).status_code == 403
    assert member_client.post(
        f"/api/v1/apps/{app_data['id']}/enable",
        headers={"X-CSRF-Token": member_csrf},
    ).status_code == 403
    row = db.execute(
        "SELECT disabled_at, disabled_by FROM apps WHERE id = ?", (app_data["id"],)
    ).fetchone()
    assert row["disabled_at"] is not None
    assert row["disabled_by"] == owner["id"]
    assert db.execute(
        "SELECT COUNT(*) FROM memberships WHERE app_id = ?", (app_data["id"],)
    ).fetchone()[0] == 2
    assert dependency_map(db, "app", app_data["id"]) == {"blocks": ">=1.0.0,<2.0.0"}
    enabled = client.post(
        f"/api/v1/apps/{app_data['id']}/enable",
        headers={"X-CSRF-Token": csrf},
    )
    assert enabled.status_code == 200
    assert enabled.get_json()["data"]["app"]["disabled"] is False
    assert client.get(f"/api/v1/apps/{app_data['id']}").status_code == 200
    settings = client.get(f"/api/v1/apps/{app_data['id']}/settings").get_json()["data"]
    assert settings["settings"]["show_backlinks"] is False
    actions = [
        row["action"]
        for row in db.execute("SELECT action FROM audit_log ORDER BY rowid").fetchall()
    ]
    assert actions[-2:] == ["app.disabled", "app.enabled"]
    assert get_app_definition(db, "pages")["key"] == "pages"
