from __future__ import annotations

from flask import Blueprint, Response, request

from ..auth import app_required, client_ip, current_user, login_required, user_agent
from ..db import get_db, transaction
from ..domain.apps import (
    leave_app,
    list_members,
    remove_member,
    update_member_role,
)
from ..domain.audit import write_audit
from .responses import success

members_api = Blueprint("members_api", __name__)


@members_api.get("/api/v1/apps/<app_id>/members")
@app_required("app.members.read")
def index(app_id: str) -> tuple[Response, int]:
    connection = get_db()
    return success({"members": list_members(connection, app_id)})


@members_api.patch("/api/v1/apps/<app_id>/members/<user_id>")
@app_required("app.members.manage")
def update_role(app_id: str, user_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        member = update_member_role(
            connection,
            app_id,
            actor["id"],
            user_id,
            payload.get("role"),
        )
        write_audit(
            connection,
            actor["id"],
            "membership.role_updated",
            "membership",
            user_id,
            app_id=app_id,
            details={"user_id": user_id, "role": member["role"]},
            ip_address=ip,
            user_agent=agent,
        )
    return success({"member": member})


@members_api.delete("/api/v1/apps/<app_id>/members/<user_id>")
@app_required("app.members.manage")
def remove(app_id: str, user_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        removed = remove_member(connection, app_id, actor["id"], user_id)
        write_audit(
            connection,
            actor["id"],
            "membership.removed",
            "membership",
            user_id,
            app_id=app_id,
            details={"user_id": user_id, "role": removed["role"]},
            ip_address=ip,
            user_agent=agent,
        )
    return success({"ok": True})


@members_api.post("/api/v1/apps/<app_id>/leave")
@login_required
def leave(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        result = leave_app(connection, app_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "membership.left",
            "membership",
            user["id"],
            app_id=app_id,
            ip_address=ip,
            user_agent=agent,
        )
    return success(result)
