from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.users import create_user


def _register(client: FlaskClient, csrf: str, email: str) -> dict:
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


def _login_client(app: Flask, email: str) -> FlaskClient:
    client = app.test_client()
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "a long password"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 200
    return client


def test_list_grant_and_revoke_administrators(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    admin = _register(client, csrf, "admin@example.com")
    with transaction(db):
        other = create_user(db, "other@example.com", "Other", "a long password")
    listed = client.get("/api/v1/instance/admins")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.get_json()["data"]["administrators"]] == [admin["id"]]
    granted = client.post(
        "/api/v1/instance/admins",
        json={"email": "OTHER@example.com"},
        headers={"X-CSRF-Token": csrf},
    )
    assert granted.status_code == 200
    assert granted.get_json()["data"]["administrator"]["is_admin"] is True
    assert sorted(
        item["id"]
        for item in client.get("/api/v1/instance/admins").get_json()["data"]["administrators"]
    ) == sorted([admin["id"], other["id"]])
    already = client.post(
        "/api/v1/instance/admins",
        json={"user_id": other["id"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert already.status_code == 409
    revoked = client.delete(
        f"/api/v1/instance/admins/{other['id']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert revoked.status_code == 200
    assert [item["id"] for item in client.get("/api/v1/instance/admins").get_json()["data"]["administrators"]] == [admin["id"]]
    audit_rows = db.execute(
        "SELECT action FROM audit_log WHERE action LIKE 'instance.%' ORDER BY rowid"
    ).fetchall()
    assert [row["action"] for row in audit_rows] == [
        "instance.admin_granted",
        "instance.admin_revoked",
    ]
    assert admin["email"] == "admin@example.com"


def test_admin_api_validations(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    admin = _register(client, csrf, "admin@example.com")
    self_revoke = client.delete(
        f"/api/v1/instance/admins/{admin['id']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert self_revoke.status_code == 409
    bad_body = client.post(
        "/api/v1/instance/admins",
        json={},
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_body.status_code == 422
    missing = client.post(
        "/api/v1/instance/admins",
        json={"email": "missing@example.com"},
        headers={"X-CSRF-Token": csrf},
    )
    assert missing.status_code == 404
    with transaction(db):
        other = create_user(db, "other@example.com", "Other", "a long password")
    not_admin = client.delete(
        f"/api/v1/instance/admins/{other['id']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert not_admin.status_code == 409


def test_non_admin_cannot_manage_administrators(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    _register(client, csrf, "admin@example.com")
    with transaction(db):
        create_user(db, "other@example.com", "Other", "a long password")
    other = _login_client(app, "other@example.com")
    other_csrf = other.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    assert other.get("/api/v1/instance/admins").status_code == 403
    response = other.post(
        "/api/v1/instance/admins",
        json={"email": "other@example.com"},
        headers={"X-CSRF-Token": other_csrf},
    )
    assert response.status_code == 403
