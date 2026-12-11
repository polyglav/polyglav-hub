from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user


def _client_with_csrf(app: Flask) -> tuple[FlaskClient, str]:
    client = app.test_client()
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    return client, csrf


def _register(client: FlaskClient, csrf: str, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "a long password",
            "display_name": email.split("@")[0].title(),
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["user"]


def _add_member(db, app_id: str, user_id: str, role: str) -> None:
    with transaction(db):
        db.execute(
            """
            INSERT INTO memberships (app_id, user_id, role, created_at, updated_at)
            VALUES (?, ?, ?, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')
            """,
            (app_id, user_id, role),
        )


def _setup(app: Flask, db):
    owner_client, owner_csrf = _client_with_csrf(app)
    owner = _register(owner_client, owner_csrf, "owner@example.com")
    with transaction(db):
        app_data = install_app(
            db,
            owner["id"],
            {"key": "pages", "name": "Pages", "slug": "pages", "join_policy": "open"},
        )
    member_client, member_csrf = _client_with_csrf(app)
    member = _register(member_client, member_csrf, "member@example.com")
    joined = member_client.post(
        f"/api/v1/apps/{app_data['id']}/join",
        headers={"X-CSRF-Token": member_csrf},
    )
    assert joined.status_code == 201
    admin_client, admin_csrf = _client_with_csrf(app)
    admin = _register(admin_client, admin_csrf, "admin@example.com")
    _add_member(db, app_data["id"], admin["id"], "admin")
    return {
        "app": app_data,
        "owner": (owner_client, owner_csrf, owner),
        "member": (member_client, member_csrf, member),
        "admin": (admin_client, admin_csrf, admin),
    }


def test_list_members_and_role_update(app: Flask, db) -> None:
    setup = _setup(app, db)
    app_id = setup["app"]["id"]
    owner_client, owner_csrf, owner = setup["owner"]
    member_client, member_csrf, member = setup["member"]
    listed = owner_client.get(f"/api/v1/apps/{app_id}/members")
    assert listed.status_code == 200
    members = listed.get_json()["data"]["members"]
    assert {item["email"] for item in members} == {
        "owner@example.com",
        "member@example.com",
        "admin@example.com",
    }
    promoted = owner_client.patch(
        f"/api/v1/apps/{app_id}/members/{member['id']}",
        json={"role": "admin"},
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert promoted.status_code == 200
    assert promoted.get_json()["data"]["member"]["role"] == "admin"
    assert owner["email"] == "owner@example.com"
    assert member["email"] == "member@example.com"
    assert member_client.get(f"/api/v1/apps/{app_id}").status_code == 200
    assert member_client.patch(
        f"/api/v1/apps/{app_id}/members/{owner['id']}",
        json={"role": "admin"},
        headers={"X-CSRF-Token": member_csrf},
    ).status_code == 403


def test_owner_and_self_role_protections(app: Flask, db) -> None:
    setup = _setup(app, db)
    app_id = setup["app"]["id"]
    owner_client, owner_csrf, owner = setup["owner"]
    member_client, member_csrf, member = setup["member"]
    admin_client, admin_csrf, admin = setup["admin"]
    self_change = owner_client.patch(
        f"/api/v1/apps/{app_id}/members/{owner['id']}",
        json={"role": "admin"},
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert self_change.status_code == 409
    admin_grant = admin_client.patch(
        f"/api/v1/apps/{app_id}/members/{member['id']}",
        json={"role": "owner"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert admin_grant.status_code == 403
    admin_change_owner = admin_client.patch(
        f"/api/v1/apps/{app_id}/members/{owner['id']}",
        json={"role": "admin"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert admin_change_owner.status_code == 403
    admin_change_guest = admin_client.patch(
        f"/api/v1/apps/{app_id}/members/{member['id']}",
        json={"role": "guest"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert admin_change_guest.status_code == 200
    assert admin_change_guest.get_json()["data"]["member"]["role"] == "guest"
    invalid = owner_client.patch(
        f"/api/v1/apps/{app_id}/members/{member['id']}",
        json={"role": "root"},
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert invalid.status_code == 422
    assert member_client.get(f"/api/v1/apps/{app_id}").status_code == 200


def test_remove_member_and_leave(app: Flask, db) -> None:
    setup = _setup(app, db)
    app_id = setup["app"]["id"]
    owner_client, owner_csrf, owner = setup["owner"]
    member_client, member_csrf, member = setup["member"]
    admin_client, admin_csrf, admin = setup["admin"]
    admin_remove_owner = admin_client.delete(
        f"/api/v1/apps/{app_id}/members/{owner['id']}",
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert admin_remove_owner.status_code == 403
    self_remove = owner_client.delete(
        f"/api/v1/apps/{app_id}/members/{owner['id']}",
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert self_remove.status_code == 409
    left = member_client.post(
        f"/api/v1/apps/{app_id}/leave",
        headers={"X-CSRF-Token": member_csrf},
    )
    assert left.status_code == 200
    assert member_client.get(f"/api/v1/apps/{app_id}").status_code == 403
    last_owner = owner_client.post(
        f"/api/v1/apps/{app_id}/leave",
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert last_owner.status_code == 409
    promote = owner_client.patch(
        f"/api/v1/apps/{app_id}/members/{admin['id']}",
        json={"role": "owner"},
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert promote.status_code == 200
    leave = owner_client.post(
        f"/api/v1/apps/{app_id}/leave",
        headers={"X-CSRF-Token": owner_csrf},
    )
    assert leave.status_code == 200
    remaining = admin_client.get(f"/api/v1/apps/{app_id}/members").get_json()["data"]["members"]
    assert [item["user_id"] for item in remaining] == [admin["id"]]
