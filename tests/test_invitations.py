from __future__ import annotations

import pytest
from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import get_membership, install_app
from polyglav_hub.domain.invitations import (
    accept_invitation,
    create_invitation,
    list_invitations,
    revoke_invitation,
)
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError


def test_create_list_and_revoke_invitation(db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        app = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages"})
        invitation, raw_token, url = create_invitation(
            db,
            app["id"],
            owner["id"],
            "Invitee@Example.com",
            "member",
            base_url="https://hub.example.com/",
            lifetime_days=7,
        )
    assert invitation["email"] == "invitee@example.com"
    assert invitation["role"] == "member"
    assert invitation["status"] == "pending"
    assert "token_hash" not in invitation
    assert url == f"https://hub.example.com/invite/{raw_token}"
    row = db.execute("SELECT token_hash FROM invitations WHERE id = ?", (invitation["id"],)).fetchone()
    assert row["token_hash"] != raw_token
    assert [item["id"] for item in list_invitations(db, app["id"])] == [invitation["id"]]
    assert list_invitations(db, app["id"], pending_only=True)[0]["id"] == invitation["id"]
    with pytest.raises(ApiError) as error:
        create_invitation(db, app["id"], owner["id"], "invitee@example.com", "member")
    assert error.value.status == 409
    with pytest.raises(ApiError) as error:
        create_invitation(db, app["id"], owner["id"], "other@example.com", "owner")
    assert error.value.status == 422
    with pytest.raises(ApiError) as error:
        create_invitation(db, app["id"], owner["id"], "bad-email", "member")
    assert error.value.status == 422
    with transaction(db):
        revoked = revoke_invitation(db, app["id"], invitation["id"])
    assert revoked["status"] == "revoked"
    with pytest.raises(ApiError) as error:
        revoke_invitation(db, app["id"], invitation["id"])
    assert error.value.status == 409


def test_accept_invitation_rules(db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        invitee = create_user(db, "invitee@example.com", "Invitee", "a long password")
        wrong = create_user(db, "wrong@example.com", "Wrong", "a long password")
        app = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages"})
        invitation, raw_token, _url = create_invitation(
            db,
            app["id"],
            owner["id"],
            "invitee@example.com",
            "admin",
        )
    with pytest.raises(ApiError) as error:
        accept_invitation(db, raw_token, wrong["id"])
    assert error.value.status == 403
    with transaction(db):
        result = accept_invitation(db, raw_token, invitee["id"])
    assert result["app"]["id"] == app["id"]
    assert result["membership"]["role"] == "admin"
    assert result["invitation"]["status"] == "accepted"
    assert get_membership(db, app["id"], invitee["id"])["role"] == "admin"
    with pytest.raises(ApiError) as error:
        accept_invitation(db, raw_token, invitee["id"])
    assert error.value.status == 409
    with pytest.raises(ApiError) as error:
        accept_invitation(db, "missing-token", invitee["id"])
    assert error.value.status == 404
    with transaction(db):
        expired, expired_token, _ = create_invitation(
            db,
            app["id"],
            owner["id"],
            "expired@example.com",
            "member",
        )
        db.execute(
            "UPDATE invitations SET expires_at = ? WHERE id = ?",
            ("2020-01-01T00:00:00+00:00", expired["id"]),
        )
        expired_user = create_user(db, "expired@example.com", "Expired", "a long password")
    with pytest.raises(ApiError) as error:
        accept_invitation(db, expired_token, expired_user["id"])
    assert error.value.status == 409
    assert invitation["id"] != expired["id"]


def _register(client: FlaskClient, csrf: str, email: str) -> str:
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
    return response.get_json()["data"]["user"]["id"]


def test_invitation_api_flow(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    owner_id = _register(client, csrf, "owner@example.com")
    with transaction(db):
        team = install_app(db, owner_id, {"key": "pages", "name": "Pages", "slug": "pages"})
    created = client.post(
        f"/api/v1/apps/{team['id']}/invitations",
        json={"email": "invitee@example.com", "role": "member"},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    data = created.get_json()["data"]
    invite_url = data["invite_url"]
    token = invite_url.rsplit("/", 1)[-1]
    assert data["invitation"]["status"] == "pending"
    listed = client.get(f"/api/v1/apps/{team['id']}/invitations?pending=1")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.get_json()["data"]["invitations"]] == [
        data["invitation"]["id"]
    ]
    invitee = app.test_client()
    invitee_csrf = invitee.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    _register(invitee, invitee_csrf, "invitee@example.com")
    accepted = invitee.post(
        f"/api/v1/invitations/{token}/accept",
        headers={"X-CSRF-Token": invitee_csrf},
    )
    assert accepted.status_code == 200
    assert accepted.get_json()["data"]["membership"]["role"] == "member"
    revoke_created = client.post(
        f"/api/v1/apps/{team['id']}/invitations",
        json={"email": "second@example.com", "role": "guest"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]
    revoked = client.delete(
        f"/api/v1/apps/{team['id']}/invitations/{revoke_created['invitation']['id']}",
        headers={"X-CSRF-Token": csrf},
    )
    assert revoked.status_code == 200
    assert revoked.get_json()["data"]["invitation"]["status"] == "revoked"
    denied = invitee.post(
        f"/api/v1/apps/{team['id']}/invitations",
        json={"email": "third@example.com", "role": "member"},
        headers={"X-CSRF-Token": invitee_csrf},
    )
    assert denied.status_code == 403
