from __future__ import annotations

from polyglav_hub.db import transaction
from polyglav_hub.domain.access_requests import (
    approve_access_request,
    deny_access_request,
    request_app_access,
)
from polyglav_hub.domain.apps import (
    disable_app,
    enable_app,
    install_app,
    leave_app,
    remove_member,
    update_app,
    update_member_role,
)
from polyglav_hub.domain.invitations import accept_invitation, create_invitation
from polyglav_hub.domain.users import create_user


def _rows(db, user_id):
    return db.execute(
        "SELECT type, actor_id, entity_type, entity_id FROM notifications WHERE user_id = ? ORDER BY rowid",
        (user_id,),
    ).fetchall()


def test_notification_event_wiring_for_invites_requests_and_membership(app, db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        admin = create_user(db, "admin@example.com", "Admin", "a long password")
        member = create_user(db, "member@example.com", "Member", "a long password")
        requester = create_user(db, "requester@example.com", "Requester", "a long password")
        invitee = create_user(db, "invitee@example.com", "Invitee", "a long password")
        denied_user = create_user(db, "denied@example.com", "Denied", "a long password")
        app_row = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages"})
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'admin', 'now', 'now')",
            (app_row["id"], admin["id"]),
        )
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_row["id"], member["id"]),
        )
    with app.app_context(), transaction(db):
        invitation, token, _url = create_invitation(db, app_row["id"], owner["id"], "invitee@example.com", "member")
        accept_invitation(db, token, invitee["id"])
        accepted = _rows(db, owner["id"])
        assert [(row["type"], row["actor_id"]) for row in accepted] == [
            ("invitation.accepted", invitee["id"])
        ]
        request = request_app_access(db, app_row["id"], requester["id"], "Please")
        for recipient in (owner, admin):
            assert [row["type"] for row in _rows(db, recipient["id"])][-1] == "access_request.created"
        assert [row["type"] for row in _rows(db, requester["id"])] == []
        assert [row["type"] for row in _rows(db, member["id"])] == []
        approve_access_request(db, app_row["id"], request["id"], owner["id"])
        assert [row["type"] for row in _rows(db, requester["id"])][-1] == "access_request.approved"
        update_member_role(db, app_row["id"], owner["id"], member["id"], "guest")
        assert [row["type"] for row in _rows(db, member["id"])][-1] == "membership.role_updated"
        leave_app(db, app_row["id"], member["id"])
        assert [row["type"] for row in _rows(db, owner["id"])][-1] == "membership.left"
        remove_member(db, app_row["id"], owner["id"], admin["id"])
        assert [row["type"] for row in _rows(db, admin["id"])][-1] == "membership.removed"
        update_app(db, app_row["id"], description="Changed", actor_id=owner["id"])
        assert [row["type"] for row in _rows(db, invitee["id"])][-1] == "app.updated"
        assert all(row["actor_id"] != owner["id"] for row in _rows(db, owner["id"]))
        disable_app(db, app_row["id"], owner["id"])
        assert [row["type"] for row in _rows(db, invitee["id"])][-1] == "app.disabled"
        enable_app(db, app_row["id"], owner["id"])
        assert [row["type"] for row in _rows(db, invitee["id"])][-1] == "app.enabled"
    with app.app_context(), transaction(db):
        second = request_app_access(db, app_row["id"], denied_user["id"], "Please")
        deny_access_request(db, app_row["id"], second["id"], owner["id"])
        assert [row["type"] for row in _rows(db, denied_user["id"])][-1] == "access_request.denied"
