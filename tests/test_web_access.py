from __future__ import annotations

import re
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.access_requests import request_app_access
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _register(client: FlaskClient, email: str = "owner@example.com"):
    token = _csrf(client.get("/register").get_data(as_text=True))
    response = client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": email.split("@")[0].title(),
            "email": email,
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )
    assert response.status_code == 302


def _setup(app: Flask, client: FlaskClient, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    sync_catalog(db, [str(FIXTURE_PACKAGES)], kernel_version="0.4.0")
    _register(client)
    token = _csrf(client.get("/apps/catalog").get_data(as_text=True))
    client.post("/apps/catalog/sample-app/install", data={"_csrf": token})
    row = db.execute("SELECT id FROM apps WHERE definition_key = 'sample-app'").fetchone()
    with transaction(db):
        db.execute("UPDATE apps SET join_policy = 'invite_only' WHERE id = ?", (row["id"],))
    return row["id"]


def test_access_people_invitations_requests_and_roles(
    app: Flask, client: FlaskClient, db, monkeypatch
) -> None:
    app_id = _setup(app, client, db, monkeypatch)
    page = client.get("/a/sample-app/access")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "People" in html and "Pending invitations" in html and "Requests" in html
    assert "owner@example.com" in html
    tabs = client.get("/a/sample-app/access?tab=pending")
    pending_html = tabs.get_data(as_text=True)
    token = _csrf(pending_html)
    invited = client.post(
        "/a/sample-app/invitations",
        data={"_csrf": token, "email": "invitee@example.com", "role": "member"},
    )
    assert invited.status_code == 302
    after_invite = client.get("/a/sample-app/access?tab=pending").get_data(as_text=True)
    assert "invitee@example.com" in after_invite
    invite_url = re.search(r'/invite/([A-Za-z0-9_-]+)', after_invite)
    assert invite_url
    invitee = app.test_client()
    _register(invitee, "invitee@example.com")
    invitee_csrf = _csrf(invitee.get(f"/invite/{invite_url.group(1)}").get_data(as_text=True))
    accepted = invitee.post(
        f"/invite/{invite_url.group(1)}/accept", data={"_csrf": invitee_csrf}
    )
    assert accepted.status_code == 302
    people = client.get("/a/sample-app/access?tab=people").get_data(as_text=True)
    assert "invitee@example.com" in people
    invitee_id = db.execute("SELECT id FROM users WHERE email = 'invitee@example.com'").fetchone()["id"]
    promoted = client.post(
        f"/a/sample-app/members/{invitee_id}/role",
        data={"_csrf": token, "role": "admin"},
    )
    assert promoted.status_code == 302
    assert db.execute(
        "SELECT role FROM memberships WHERE app_id = ? AND user_id = ?", (app_id, invitee_id)
    ).fetchone()["role"] == "admin"
    # Promoted admin can open app settings; removed member loses access below.
    assert invitee.get("/a/sample-app/settings").status_code == 200
    # Invite + revoke another address.
    second_invite = client.post(
        "/a/sample-app/invitations",
        data={"_csrf": token, "email": "other@example.com", "role": "member"},
    )
    assert second_invite.status_code == 302
    with transaction(db):
        other_request = request_app_access(
            db,
            app_id,
            create_user(db, "requester@example.com", "Requester", "a long password")["id"],
            "Please add me",
        )
    requests_page = client.get("/a/sample-app/access?tab=requests").get_data(as_text=True)
    assert "requester@example.com" in requests_page
    assert "Please add me" in requests_page
    req_token = _csrf(requests_page)
    approved = client.post(
        f"/a/sample-app/access-requests/{other_request['id']}/approve",
        data={"_csrf": req_token},
    )
    assert approved.status_code == 302
    assert db.execute(
        "SELECT role FROM memberships WHERE app_id = ? AND user_id = ?",
        (app_id, other_request["user_id"]),
    ).fetchone()["role"] == "member"
    removed = client.post(
        f"/a/sample-app/members/{invitee_id}/remove",
        data={"_csrf": req_token},
    )
    assert removed.status_code == 302
    assert db.execute(
        "SELECT COUNT(*) FROM memberships WHERE app_id = ? AND user_id = ?", (app_id, invitee_id)
    ).fetchone()[0] == 0
    assert invitee.get("/a/sample-app/settings").status_code == 403
    requester_client = app.test_client()
    login_token = _csrf(requester_client.get("/login").get_data(as_text=True))
    requester_client.post(
        "/login",
        data={
            "_csrf": login_token,
            "email": "requester@example.com",
            "password": "a long password",
        },
    )
    requester_page = requester_client.get("/a/sample-app/access").get_data(as_text=True)
    requester_token = _csrf(requester_page)
    left = requester_client.post("/a/sample-app/leave", data={"_csrf": requester_token})
    assert left.status_code == 302
    assert left.headers["Location"].endswith("/apps")
    last_owner = client.post("/a/sample-app/leave", data={"_csrf": req_token})
    assert last_owner.status_code == 302
    assert last_owner.headers["Location"].endswith("/access?tab=people")
