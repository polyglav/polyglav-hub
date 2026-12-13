from __future__ import annotations

from flask import Blueprint, Response, request

from ..auth import (
    app_required,
    client_ip,
    current_user,
    login_required,
    user_agent,
)
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.instance_settings import current_setting
from ..domain.invitations import (
    accept_invitation,
    create_invitation,
    list_invitations,
    preview_invitation,
    revoke_invitation,
)
from .responses import success

invitations_api = Blueprint("invitations_api", __name__)


@invitations_api.post("/api/v1/apps/<app_id>/invitations")
@app_required("app.invite")
def create(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        invitation, _raw_token, invite_url = create_invitation(
            connection,
            app_id,
            user["id"],
            payload.get("email"),
            payload.get("role", "member"),
            base_url=str(current_setting("BASE_URL", "http://127.0.0.1:8080")),
            lifetime_days=int(current_setting("INVITATION_LIFETIME_DAYS", 7)),
        )
        write_audit(
            connection,
            user["id"],
            "invitation.created",
            "invitation",
            invitation["id"],
            app_id=app_id,
            details={"email": invitation["email"], "role": invitation["role"]},
            ip_address=ip,
            user_agent=agent,
        )
    return success({"invitation": invitation, "invite_url": invite_url}, 201)


@invitations_api.get("/api/v1/apps/<app_id>/invitations")
@app_required("app.members.read")
def index(app_id: str) -> tuple[Response, int]:
    connection = get_db()
    pending_only = request.args.get("pending") in {"1", "true", "yes"}
    return success({"invitations": list_invitations(connection, app_id, pending_only=pending_only)})


@invitations_api.delete("/api/v1/apps/<app_id>/invitations/<invitation_id>")
@app_required("app.invite")
def revoke(app_id: str, invitation_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        revoked = revoke_invitation(connection, app_id, invitation_id)
        write_audit(
            connection,
            user["id"],
            "invitation.revoked",
            "invitation",
            revoked["id"],
            app_id=app_id,
            details={"email": revoked["email"]},
            ip_address=ip,
            user_agent=agent,
        )
    return success({"invitation": revoked})


@invitations_api.post("/api/v1/invitations/<raw_token>/accept")
@login_required
def accept(raw_token: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        result = accept_invitation(connection, raw_token, user["id"])
        write_audit(
            connection,
            user["id"],
            "invitation.accepted",
            "invitation",
            result["invitation"]["id"],
            app_id=result["app"]["id"],
            details={"role": result["membership"]["role"]},
            ip_address=ip,
            user_agent=agent,
        )
    return success(result)


@invitations_api.get("/api/v1/invitations/<raw_token>")
def preview(raw_token: str) -> tuple[Response, int]:
    from .responses import success

    invitation = preview_invitation(get_db(), raw_token)
    return success({"invitation": invitation})
