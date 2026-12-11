from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.auth import create_session
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user


def _definition(key: str, name: str, **extra):
    return {"key": key, "name": name, "slug": key, **extra}


def _login_client(app: Flask, client: FlaskClient, db, user_id: str) -> str:
    _session, token = create_session(db, user_id)
    client.set_cookie(app.config["AUTH_COOKIE_NAME"], token)
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.get_json()["data"]["csrf_token"]


def test_installed_app_api_has_no_create_or_delete(client: FlaskClient) -> None:
    assert client.get("/api/v1/apps").status_code == 401


def test_list_show_update_and_unavailable(app: Flask, client: FlaskClient, db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        member = create_user(db, "member@example.com", "Member", "a long password")
        pages = install_app(
            db,
            owner["id"],
            _definition("pages", "Pages", description="Initial", join_policy="open"),
        )
        databases = install_app(
            db,
            owner["id"],
            _definition("databases", "Databases"),
        )
    csrf = _login_client(app, client, db, owner["id"])
    listed = client.get("/api/v1/apps")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.get_json()["data"]["apps"]] == [
        databases["id"],
        pages["id"],
    ]
    detail = client.get(f"/api/v1/apps/{pages['id']}")
    assert detail.status_code == 200
    assert detail.get_json()["data"]["app"]["role"] == "owner"
    assert detail.get_json()["data"]["membership"]["role"] == "owner"
    updated = client.patch(
        f"/api/v1/apps/{pages['id']}",
        json={"description": "Updated", "join_policy": "invite_only"},
        headers={"X-CSRF-Token": csrf},
    )
    assert updated.status_code == 200
    assert updated.get_json()["data"]["app"]["description"] == "Updated"
    rejected = client.patch(
        f"/api/v1/apps/{pages['id']}",
        json={"name": "Renamed"},
        headers={"X-CSRF-Token": csrf},
    )
    assert rejected.status_code == 422
    assert rejected.get_json()["error"]["details"]["fields"] == ["name"]
    assert client.delete(
        f"/api/v1/apps/{pages['id']}",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 405
    assert client.post(
        "/api/v1/apps",
        json={"name": "Blank", "slug": "blank"},
        headers={"X-CSRF-Token": csrf},
    ).status_code == 405

    _login_client(app, client, db, member["id"])
    member_list = client.get("/api/v1/apps").get_json()["data"]
    assert member_list["apps"] == []
    assert [item["id"] for item in member_list["unavailable_apps"]] == [
        databases["id"],
        pages["id"],
    ]
    assert "owner_id" not in member_list["unavailable_apps"][0]
    assert client.patch(
        f"/api/v1/apps/{pages['id']}",
        json={"description": "Nope"},
        headers={"X-CSRF-Token": client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]},
    ).status_code == 403


def test_open_installed_app_join_and_locked_denial(app: Flask, client: FlaskClient, db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        member = create_user(db, "member@example.com", "Member", "a long password")
        open_app = install_app(
            db,
            owner["id"],
            _definition("pages", "Pages", join_policy="open"),
        )
        locked_app = install_app(db, owner["id"], _definition("databases", "Databases"))
    csrf = _login_client(app, client, db, member["id"])
    joined = client.post(
        f"/api/v1/apps/{open_app['id']}/join",
        headers={"X-CSRF-Token": csrf},
    )
    assert joined.status_code == 201
    assert joined.get_json()["data"]["app"]["role"] == "member"
    assert [item["id"] for item in client.get("/api/v1/apps").get_json()["data"]["apps"]] == [
        open_app["id"]
    ]
    assert client.post(
        f"/api/v1/apps/{open_app['id']}/join",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 409
    assert client.post(
        f"/api/v1/apps/{locked_app['id']}/join",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 403
    audit_rows = db.execute(
        "SELECT action FROM audit_log WHERE app_id = ? ORDER BY rowid",
        (open_app["id"],),
    ).fetchall()
    assert [row["action"] for row in audit_rows] == ["app.joined"]
