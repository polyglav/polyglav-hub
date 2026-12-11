from __future__ import annotations

from flask import Blueprint, Response, g, request

from ..auth import (
    client_ip,
    current_auth_method,
    current_user,
    login_required,
    revoke_user_sessions,
    user_agent,
)
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.instance_settings import current_setting
from ..domain.users import change_password, update_user_profile
from .responses import success

account_api = Blueprint("account_api", __name__, url_prefix="/api/v1/me")


@account_api.get("")
@login_required
def get_profile() -> tuple[Response, int]:
    return success({"user": current_user()})


@account_api.patch("")
@login_required
def update_profile() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        updated = update_user_profile(
            connection,
            user["id"],
            display_name=payload.get("display_name") if "display_name" in payload else None,
            email=payload.get("email") if "email" in payload else None,
        )
        write_audit(
            connection,
            user["id"],
            "user.profile_updated",
            "user",
            user["id"],
            details={"fields": sorted(key for key in ("display_name", "email") if key in payload)},
            ip_address=ip,
            user_agent=agent,
        )
    return success({"user": updated})


@account_api.post("/password")
@login_required
def update_password() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        updated = change_password(
            connection,
            user["id"],
            payload.get("current_password"),
            payload.get("new_password"),
            min_password_length=int(current_setting("PASSWORD_MIN_LENGTH", 10)),
        )
        keep = g.session["id"] if current_auth_method() == "cookie" and g.get("session") else None
        revoke_user_sessions(connection, user["id"], keep_session_id=keep)
        write_audit(
            connection,
            user["id"],
            "user.password_changed",
            "user",
            user["id"],
            ip_address=ip,
            user_agent=agent,
        )
    return success({"user": updated})
