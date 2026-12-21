from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.users import create_user


def _register(client: FlaskClient, csrf: str, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a long password", "display_name": "User"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["user"]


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


def test_role_and_user_management_api(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    admin = _register(client, csrf, "admin@example.com")
    with transaction(db):
        other = create_user(db, "other@example.com", "Other", "a long password")
    roles = client.get("/api/v1/instance/roles")
    assert roles.status_code == 200
    assert {item["key"] for item in roles.get_json()["data"]["roles"]} >= {"administrator", "member"}
    created = client.post(
        "/api/v1/instance/roles",
        json={"key": "installer", "name": "Installer", "permissions": ["hub.apps.install"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    role = created.get_json()["data"]["role"]
    assert role["permissions"] == ["hub.apps.install"]
    bad = client.post(
        "/api/v1/instance/roles",
        json={"key": "bad", "name": "Bad", "permissions": ["unknown"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad.status_code == 422
    assigned = client.put(
        f"/api/v1/instance/users/{other['id']}/roles",
        json={"roles": ["member", "installer"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert assigned.status_code == 200
    assert {r["key"] for r in assigned.get_json()["data"]["user"]["roles"]} == {"member", "installer"}
    listed = client.get("/api/v1/instance/users?q=other")
    assert listed.status_code == 200
    assert [item["email"] for item in listed.get_json()["data"]["users"]] == ["other@example.com"]
    disabled = client.post(
        f"/api/v1/instance/users/{other['id']}/disable", headers={"X-CSRF-Token": csrf}
    )
    assert disabled.status_code == 200
    assert disabled.get_json()["data"]["user"]["disabled_at"]
    login_denied = client.post(
        "/api/v1/auth/login",
        json={"email": "other@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": csrf},
    )
    assert login_denied.status_code == 401
    enabled = client.post(
        f"/api/v1/instance/users/{other['id']}/enable", headers={"X-CSRF-Token": csrf}
    )
    assert enabled.status_code == 200
    assert enabled.get_json()["data"]["user"]["disabled_at"] is None
    self_disable = client.post(
        f"/api/v1/instance/users/{admin['id']}/disable", headers={"X-CSRF-Token": csrf}
    )
    assert self_disable.status_code == 409
    deleted = client.delete(
        f"/api/v1/instance/users/{other['id']}", headers={"X-CSRF-Token": csrf}
    )
    assert deleted.status_code == 200
    assert deleted.get_json()["data"]["user"]["deleted_at"]
    assert client.get("/api/v1/instance/users").get_json()["data"]["users"][0]["id"] == admin["id"]
    deleted_list = client.get("/api/v1/instance/users?status=deleted").get_json()["data"]["users"]
    assert [item["email"] for item in deleted_list] == ["other@example.com"]
    restored = client.post(
        f"/api/v1/instance/users/{other['id']}/restore", headers={"X-CSRF-Token": csrf}
    )
    assert restored.status_code == 200
    assert restored.get_json()["data"]["user"]["deleted_at"] is None
    member_client, member_csrf = _login(app, "other@example.com")
    assert member_client.get("/api/v1/instance/roles").status_code == 403
    assert (
        member_client.put(
            f"/api/v1/instance/users/{admin['id']}/roles",
            json={"roles": ["member"]},
            headers={"X-CSRF-Token": member_csrf},
        ).status_code
        == 403
    )
    deleted = client.delete(
        f"/api/v1/instance/roles/{role['id']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert deleted.status_code == 409
