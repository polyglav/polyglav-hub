from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.tokens import create_token
from polyglav_hub.domain.users import create_user


def _register(client: FlaskClient, csrf: str) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": "a long password",
            "display_name": "Owner",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["user"]


def test_create_list_and_use_bearer_token(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    _register(client, csrf)
    created = client.post(
        "/api/v1/tokens",
        json={"name": "Automation", "scopes": ["app.read"], "expires_at": "2030-01-01T00:00:00+00:00"},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    payload = created.get_json()["data"]
    raw_token = payload["token"]
    record = payload["api_token"]
    assert raw_token.startswith("pgh_")
    assert record["name"] == "Automation"
    assert record["scopes"] == ["app.read"]
    assert record["token_prefix"] == raw_token[:12]
    assert "token" not in record
    assert "token_hash" not in record
    row = db.execute("SELECT token_hash FROM api_tokens WHERE id = ?", (record["id"],)).fetchone()
    assert row["token_hash"] != raw_token
    listed = client.get("/api/v1/tokens")
    assert listed.status_code == 200
    tokens = listed.get_json()["data"]["tokens"]
    assert [token["id"] for token in tokens] == [record["id"]]
    assert "token" not in tokens[0]
    automation = app.test_client()
    response = automation.get(
        "/api/v1/me",
        headers={"Authorization": f"Bearer {raw_token}"},
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["user"]["email"] == "owner@example.com"
    session = automation.get(
        "/api/v1/auth/session",
        headers={"Authorization": f"Bearer {raw_token}"},
    )
    assert session.get_json()["data"]["auth_method"] == "bearer"
    assert session.get_json()["data"]["api_token"]["id"] == record["id"]
    assert automation.get(
        "/api/v1/tokens",
        headers={"Authorization": f"Bearer {raw_token}"},
    ).status_code == 200


def test_revoke_token(client: FlaskClient, csrf: str, db) -> None:
    _register(client, csrf)
    created = client.post(
        "/api/v1/tokens",
        json={"name": "Short lived"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]
    token_id = created["api_token"]["id"]
    raw_token = created["token"]
    revoked = client.delete(
        f"/api/v1/tokens/{token_id}",
        headers={"X-CSRF-Token": csrf},
    )
    assert revoked.status_code == 200
    assert client.delete(
        f"/api/v1/tokens/{token_id}",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 409
    response = client.get("/api/v1/me", headers={"Authorization": f"Bearer {raw_token}"})
    assert response.status_code == 401
    assert client.get("/api/v1/tokens").get_json()["data"]["tokens"] == []


def test_token_validation_and_isolation(client: FlaskClient, csrf: str, db) -> None:
    user = _register(client, csrf)
    assert client.post(
        "/api/v1/tokens",
        json={"name": ""},
        headers={"X-CSRF-Token": csrf},
    ).status_code == 422
    assert client.post(
        "/api/v1/tokens",
        json={"name": "Bad", "scopes": ["Bad Scope"]},
        headers={"X-CSRF-Token": csrf},
    ).status_code == 422
    assert client.post(
        "/api/v1/tokens",
        json={"name": "Past", "expires_at": "2020-01-01T00:00:00+00:00"},
        headers={"X-CSRF-Token": csrf},
    ).status_code == 422
    with transaction(db):
        other = create_user(db, "other@example.com", "Other", "a long password")
        other_token, _ = create_token(db, other["id"], "Other token")
    assert client.get("/api/v1/tokens").get_json()["data"]["tokens"] == []
    assert client.delete(
        f"/api/v1/tokens/{other_token['id']}",
        headers={"X-CSRF-Token": csrf},
    ).status_code == 404
    assert user["email"] == "owner@example.com"
