from __future__ import annotations

from flask import Blueprint, Response, current_app, request

from ..auth import client_ip, current_user, hub_required, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.instance_settings import (
    deployment_summary,
    effective_settings,
    update_settings,
)
from ..domain.users import (
    get_user_by_email,
    list_administrators,
    set_administrator,
)
from ..errors import ApiError
from .responses import success

instance_api = Blueprint("instance_api", __name__, url_prefix="/api/v1/instance")


@instance_api.get("/settings")
@hub_required("hub.settings.read")
def get_settings() -> tuple[Response, int]:
    connection = get_db()
    return success(
        {
            "settings": effective_settings(connection),
            "deployment": deployment_summary(current_app.config),
        }
    )


@instance_api.patch("/settings")
@hub_required("hub.settings.manage")
def patch_settings() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Settings body must be an object", 422)
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        settings = update_settings(connection, user["id"], payload)
        write_audit(
            connection,
            user["id"],
            "instance.settings_updated",
            "instance",
            None,
            details={"keys": sorted(payload)},
            ip_address=ip,
            user_agent=agent,
        )
    return success(
        {
            "settings": settings,
            "deployment": deployment_summary(current_app.config),
        }
    )


@instance_api.get("/admins")
@hub_required("hub.users.read")
def list_admins() -> tuple[Response, int]:
    connection = get_db()
    return success({"administrators": list_administrators(connection)})


@instance_api.post("/admins")
@hub_required("hub.users.manage")
def grant_admin() -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    user_id = str(payload.get("user_id") or "").strip()
    if not user_id:
        email = str(payload.get("email") or "").strip()
        if not email:
            raise ApiError(
                "validation_error",
                "Provide user_id or email",
                422,
                {"field": "email"},
            )
        target = get_user_by_email(connection, email)
        if target is None:
            raise ApiError("not_found", "User not found", 404)
        user_id = str(target["id"])
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        updated = set_administrator(connection, actor["id"], user_id, True)
        write_audit(
            connection,
            actor["id"],
            "instance.admin_granted",
            "user",
            user_id,
            details={"email": updated["email"]},
            ip_address=ip,
            user_agent=agent,
        )
    return success({"administrator": updated})


@instance_api.delete("/admins/<user_id>")
@hub_required("hub.users.manage")
def revoke_admin(user_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        updated = set_administrator(connection, actor["id"], user_id, False)
        write_audit(
            connection,
            actor["id"],
            "instance.admin_revoked",
            "user",
            user_id,
            details={"email": updated["email"]},
            ip_address=ip,
            user_agent=agent,
        )
    return success({"ok": True})
