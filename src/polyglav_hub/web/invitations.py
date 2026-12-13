from __future__ import annotations

from flask import Blueprint, redirect, render_template, request

from ..auth import client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.invitations import accept_invitation, preview_invitation
from ..errors import ApiError

web_invitations = Blueprint("web_invitations", __name__)


@web_invitations.get("/invite/<raw_token>")
def preview(raw_token: str):
    invitation = preview_invitation(get_db(), raw_token)
    return render_template("auth/invite.html", invitation=invitation, token=raw_token)


@web_invitations.post("/invite/<raw_token>/accept")
def accept(raw_token: str):
    user = current_user()
    if user is None:
        return redirect(f"/login?next=/invite/{raw_token}")
    connection = get_db()
    try:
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
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        try:
            invitation = preview_invitation(connection, raw_token)
        except ApiError:
            invitation = {
                "app": {"name": ""},
                "email": "",
                "role": "",
                "status": "invalid",
            }
        return (
            render_template(
                "auth/invite.html",
                invitation=invitation,
                token=raw_token,
                error=error.message,
            ),
            error.status,
        )
    return redirect(f"/a/{result['app']['slug']}")
