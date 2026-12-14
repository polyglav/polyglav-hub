from __future__ import annotations

from flask import Blueprint, Response, g, request

from ..auth import app_required, client_ip, current_user, login_required, user_agent
from ..db import get_db, transaction
from ..domain.app_visibility import set_app_visibility
from ..domain.apps import (
    disable_app,
    enable_app,
    get_app,
    get_membership,
    join_open_app,
    list_apps_for_user,
    list_unavailable_apps,
    update_app,
)
from ..domain.audit import write_audit
from ..domain.permissions import require_permission
from ..errors import ApiError
from .responses import success

apps_api = Blueprint("apps_api", __name__, url_prefix="/api/v1/apps")


def _app_payload(app_data: dict, role: str) -> dict:
    return {**app_data, "role": role}


@apps_api.get("")
@login_required
def index() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    return success(
        {
            "apps": list_apps_for_user(connection, user["id"]),
            "unavailable_apps": list_unavailable_apps(connection, user["id"]),
        }
    )


@apps_api.get("/<app_id>")
@app_required("app.read")
def show(app_id: str) -> tuple[Response, int]:
    return success(
        {
            "app": _app_payload(dict(g.app), str(g.role)),
            "membership": dict(g.membership),
        }
    )


@apps_api.patch("/<app_id>")
@app_required("app.settings.manage")
def update(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    immutable = sorted(key for key in ("name", "slug", "definition_key", "install_origin") if key in payload)
    if immutable:
        raise ApiError(
            "validation_error",
            "App identity is defined by its package",
            422,
            {"fields": immutable},
        )
    connection = get_db()
    with transaction(connection):
        updated = update_app(
            connection,
            app_id,
            description=payload.get("description") if "description" in payload else None,
            join_policy=payload.get("join_policy") if "join_policy" in payload else None,
            actor_id=user["id"],
        )
        write_audit(
            connection,
            user["id"],
            "app.updated",
            "app",
            app_id,
            app_id=app_id,
            details={
                "fields": [
                    key
                    for key in ("description", "join_policy")
                    if key in payload
                ]
            },
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"app": _app_payload(updated, str(g.role))})


@apps_api.post("/<app_id>/join")
@login_required
def join(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        app_data = join_open_app(connection, app_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "app.joined",
            "app",
            app_id,
            app_id=app_id,
            details={"role": app_data.get("role")},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"app": app_data}, 201)


@apps_api.post("/<app_id>/disable")
@app_required("app.settings.manage")
def disable(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        app_data = disable_app(connection, app_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "app.disabled",
            "app",
            app_id,
            app_id=app_id,
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"app": _app_payload(app_data, str(g.role))})


@apps_api.post("/<app_id>/enable")
@login_required
def enable(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    row = get_app(connection, app_id, include_disabled=True)
    if row is None:
        raise ApiError("not_found", "App not found", 404)
    membership = get_membership(connection, app_id, user["id"])
    if membership is None:
        raise ApiError("forbidden", "You do not have access to this app", 403)
    require_permission(membership["role"], "app.settings.manage")
    with transaction(connection):
        app_data = enable_app(connection, app_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "app.enabled",
            "app",
            app_id,
            app_id=app_id,
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"app": _app_payload(app_data, membership["role"])})


@apps_api.put("/<app_id>/visibility/<user_id>")
@app_required("app.settings.manage")
def visibility(app_id: str, user_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    payload = request.get_json(silent=True)
    visible = payload.get("visible") if isinstance(payload, dict) else None
    if not isinstance(visible, bool):
        raise ApiError(
            "validation_error", "visible must be a boolean", 422, {"field": "visible"}
        )
    connection = get_db()
    with transaction(connection):
        result = set_app_visibility(
            connection,
            app_id,
            user_id,
            visible,
            actor_id=actor["id"],
        )
        write_audit(
            connection,
            actor["id"],
            "app.visibility_updated",
            "app",
            app_id,
            app_id=app_id,
            details={"user_id": user_id, "visible": visible},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success(result)
