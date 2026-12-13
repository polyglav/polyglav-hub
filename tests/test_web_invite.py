from __future__ import annotations

import re

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.invitations import create_invitation
from polyglav_hub.domain.users import create_user


def _form_csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _seed(db):
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        invitee = create_user(db, "invitee@example.com", "Invitee", "a long password")
        app = install_app(
            db,
            owner["id"],
            {"key": "pages", "name": "Pages", "slug": "pages", "join_policy": "invite_only"},
        )
        invitation, raw_token, _url = create_invitation(
            db, app["id"], owner["id"], "invitee@example.com", "member"
        )
    return owner, invitee, app, invitation, raw_token


def test_invitation_preview_api_and_page(client: FlaskClient, db) -> None:
    _owner, _invitee, _app, invitation, raw_token = _seed(db)
    response = client.get(f"/api/v1/invitations/{raw_token}")
    assert response.status_code == 200
    data = response.get_json()["data"]["invitation"]
    assert data["app"]["name"] == "Pages"
    assert data["app"]["slug"] == "pages"
    assert data["email"] == "invitee@example.com"
    assert data["role"] == "member"
    assert data["status"] == "pending"
    assert "id" not in data
    assert client.get("/api/v1/invitations/missing").status_code == 404
    page = client.get(f"/invite/{raw_token}")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Pages" in html
    assert "invitee@example.com" in html
    assert "Sign in to accept" in html
    assert "Create an account to accept" in html
    assert f"/login?next=/invite/{raw_token}" in html


def test_invitation_accept_flow_and_email_match(client: FlaskClient, db) -> None:
    owner, invitee, app, _invitation, raw_token = _seed(db)
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "invitee@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": csrf},
    )
    assert login.status_code == 200
    page = client.get(f"/invite/{raw_token}")
    token = _form_csrf(page.get_data(as_text=True))
    accepted = client.post(f"/invite/{raw_token}/accept", data={"_csrf": token})
    assert accepted.status_code == 302
    assert accepted.headers["Location"].endswith("/a/pages")
    membership = db.execute(
        "SELECT role FROM memberships WHERE app_id = ? AND user_id = ?",
        (app["id"], invitee["id"]),
    ).fetchone()
    assert membership["role"] == "member"
    second = client.post(f"/invite/{raw_token}/accept", data={"_csrf": token})
    assert second.status_code == 409
    assert "already" in second.get_data(as_text=True).lower()
    again = client.get(f"/invite/{raw_token}")
    assert "accepted" in again.get_data(as_text=True)
    assert "Accept invitation" not in again.get_data(as_text=True)
    assert owner["email"] == "owner@example.com"


def test_invitation_accept_requires_matching_login(client: FlaskClient, db) -> None:
    _owner, _invitee, _app, _invitation, raw_token = _seed(db)
    register_csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    client.post(
        "/api/v1/auth/register",
        json={
            "email": "other@example.com",
            "password": "a long password",
            "display_name": "Other",
        },
        headers={"X-CSRF-Token": register_csrf},
    )
    page = client.get(f"/invite/{raw_token}")
    token = _form_csrf(page.get_data(as_text=True))
    denied = client.post(f"/invite/{raw_token}/accept", data={"_csrf": token})
    assert denied.status_code == 403
    assert "different email" in denied.get_data(as_text=True)
