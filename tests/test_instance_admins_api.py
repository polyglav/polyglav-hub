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


def test_legacy_admin_endpoints_removed_and_admin_role_managed_through_roles(
    app: Flask, client: FlaskClient, csrf: str, db
) -> None:
    admin = _register(client, csrf, "admin@example.com")
    with transaction(db):
        other = create_user(db, "other@example.com", "Other", "a long password")
    assert client.get("/api/v1/instance/admins").status_code == 404
    assert client.post("/api/v1/instance/admins", json={"email": "other@example.com"}, headers={"X-CSRF-Token": csrf}).status_code == 404
    assert admin["is_admin"] is True
    assigned = client.put(
        f"/api/v1/instance/users/{other['id']}/roles",
        json={"roles": ["member", "administrator"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert assigned.status_code == 200
    assert assigned.get_json()["data"]["user"]["is_admin"] is True
    assert {role["key"] for role in assigned.get_json()["data"]["user"]["roles"]} == {"member", "administrator"}
    removed = client.put(
        f"/api/v1/instance/users/{other['id']}/roles",
        json={"roles": ["member"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert removed.status_code == 200
    assert removed.get_json()["data"]["user"]["is_admin"] is False
    self_revoke = client.put(
        f"/api/v1/instance/users/{admin['id']}/roles",
        json={"roles": ["member"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert self_revoke.status_code == 409
