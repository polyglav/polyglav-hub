from __future__ import annotations

from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub import cli
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.trash import add_trash_entry, list_trash, purge_trash, restore_trash
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.context import ExtensionContext


def _setup(app: Flask, client: FlaskClient, csrf: str, db):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    )
    owner = reg.get_json()["data"]["user"]
    with transaction(db):
        member = create_user(db, "member@example.com", "Member", "a long password")
        app_row = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages"})
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_row["id"], member["id"]),
        )
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    restored, purged = [], []
    ExtensionContext(registry, "test-package").add_trash_handler(
        {
            "key": "doc",
            "restore": lambda connection, entry: restored.append(entry["entity_id"]),
            "purge": lambda connection, entry: purged.append(entry["entity_id"]),
        }
    )
    return owner, member, app_row, registry, restored, purged


def test_trash_service_handlers_validation_and_active_filter(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    owner, member, app_row, registry, restored, purged = _setup(app, client, csrf, db)
    with app.app_context(), transaction(db):
        entry = add_trash_entry(db, app_row["id"], "doc", "d1", "Document one", owner["id"], payload={"x": 1})
        assert entry["payload"] == {"x": 1}
        assert [item["id"] for item in list_trash(db, app_row["id"])] == [entry["id"]]
        restore_trash(db, app_row["id"], entry["id"])
        assert restored == ["d1"]
        assert list_trash(db, app_row["id"]) == []
        second = add_trash_entry(db, app_row["id"], "doc", "d1", "Document again")
        assert second["entity_id"] == "d1"
        purge_trash(db, app_row["id"], second["id"])
        assert purged == ["d1"]
        with pytest.raises(ApiError) as error:
            add_trash_entry(db, app_row["id"], "missing", "x", "X")
        assert error.value.status == 422
        with pytest.raises(ApiError) as error:
            add_trash_entry(db, app_row["id"], "doc", "", "X")
        assert error.value.status == 422
        with pytest.raises(ApiError) as error:
            restore_trash(db, app_row["id"], "missing")
        assert error.value.status == 404
    registry.set_active_checker(lambda key: False)
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError) as error:
            add_trash_entry(db, app_row["id"], "doc", "d2", "Disabled")
        assert error.value.status == 422
    registry.set_active_checker(None)
    with app.app_context(), transaction(db):
        active_entry = add_trash_entry(db, app_row["id"], "doc", "d3", "Active")
    api_list = client.get(f"/api/v1/apps/{app_row['id']}/trash")
    assert api_list.status_code == 200
    assert api_list.get_json()["data"]["entries"][0]["id"] == active_entry["id"]
    restored_api = client.post(
        f"/api/v1/apps/{app_row['id']}/trash/{active_entry['id']}/restore",
        headers={"X-CSRF-Token": csrf},
    )
    assert restored_api.status_code == 200
    assert restored[-1] == "d3"
    second = None
    with app.app_context(), transaction(db):
        second = add_trash_entry(db, app_row["id"], "doc", "d4", "Second")
    denied = client.post(
        f"/api/v1/apps/{app_row['id']}/trash/{second['id']}/purge",
        headers={"X-CSRF-Token": "bad"},
    )
    assert denied.status_code == 403
    purged_api = client.delete(
        f"/api/v1/apps/{app_row['id']}/trash/{second['id']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert purged_api.status_code == 200
    assert purged[-1] == "d4"
    with app.app_context(), transaction(db):
        add_trash_entry(db, app_row["id"], "doc", "d5", "Visible")
    screen = client.get("/a/pages/trash")
    assert screen.status_code == 200
    assert "Restore" in screen.get_data(as_text=True)
    assert "Visible" in screen.get_data(as_text=True)
    member_client = app.test_client()
    member_csrf = member_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    member_client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert member_client.post(
        f"/api/v1/apps/{app_row['id']}/trash/x/restore",
        headers={"X-CSRF-Token": member_csrf},
    ).status_code == 403
    member_html = member_client.get("/a/pages/trash").get_data(as_text=True)
    assert "Visible" in member_html
    assert "Purge permanently" not in member_html


def test_trash_cli_purge(app: Flask, db, monkeypatch, capsys) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        app_row = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages"})
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    purged = []
    ExtensionContext(registry, "test-package").add_trash_handler(
        {
            "key": "doc",
            "restore": lambda connection, entry: None,
            "purge": lambda connection, entry: purged.append(entry["entity_id"]),
        }
    )
    with app.app_context(), transaction(db):
        add_trash_entry(db, app_row["id"], "doc", "cli-doc", "CLI Document")
    config = Path(app.config["DATA_DIR"]) / "smoke.toml"
    config.write_text(
        f'data_dir = "{app.config["DATA_DIR"]}"\ndatabase = "{app.config["DATABASE"]}"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("POLYGLAV_HUB_CONFIG", str(config))
    import polyglav_hub.app as app_module

    monkeypatch.setattr(app_module, "create_app", lambda config: app)
    assert cli.main(["trash", "purge", "--app", app_row["id"]]) == 1
    assert cli.main(["trash", "purge", "--app", app_row["id"], "--yes"]) == 0
    assert "Purged 1 item(s)" in capsys.readouterr().out
    assert purged == ["cli-doc"]
