from __future__ import annotations

from flask import Blueprint, Response, request

from ..auth import client_ip, current_user, hub_required, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.hub_permissions import (
    create_hub_role,
    delete_hub_role,
    list_hub_roles,
    require_hub_role,
    set_user_role_keys,
    update_hub_role,
)
from ..domain.hub_users import get_hub_user, list_hub_users, set_user_deleted, set_user_disabled
from ..errors import ApiError
from .responses import success

hub_admin_api = Blueprint("hub_admin_api", __name__, url_prefix="/api/v1/instance")


@hub_admin_api.get("/roles")
@hub_required("hub.roles.read")
def roles() -> tuple[Response, int]:
    return success({"roles": list_hub_roles(get_db())})


@hub_admin_api.post("/roles")
@hub_required("hub.roles.manage")
def role_create() -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Role body must be an object", 422)
    connection = get_db()
    with transaction(connection):
        role = create_hub_role(
            connection,
            actor["id"],
            key=payload.get("key"),
            name=payload.get("name"),
            description=payload.get("description", ""),
            permissions=payload.get("permissions", []),
        )
        write_audit(
            connection,
            actor["id"],
            "hub.role_created",
            "hub_role",
            role["id"],
            details={"key": role["key"], "permissions": role["permissions"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"role": role}, 201)


@hub_admin_api.get("/roles/<role_id>")
@hub_required("hub.roles.read")
def role_show(role_id: str) -> tuple[Response, int]:
    return success({"role": require_hub_role(get_db(), role_id)})


@hub_admin_api.patch("/roles/<role_id>")
@hub_required("hub.roles.manage")
def role_update(role_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Role body must be an object", 422)
    connection = get_db()
    with transaction(connection):
        role = update_hub_role(
            connection,
            role_id,
            name=payload.get("name") if "name" in payload else None,
            description=payload.get("description") if "description" in payload else None,
            permissions=payload.get("permissions") if "permissions" in payload else None,
        )
        write_audit(
            connection,
            actor["id"],
            "hub.role_updated",
            "hub_role",
            role_id,
            details={"key": role["key"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"role": role})


@hub_admin_api.delete("/roles/<role_id>")
@hub_required("hub.roles.manage")
def role_delete(role_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    connection = get_db()
    with transaction(connection):
        delete_hub_role(connection, role_id)
        write_audit(
            connection,
            actor["id"],
            "hub.role_deleted",
            "hub_role",
            role_id,
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"ok": True})


@hub_admin_api.get("/users")
@hub_required("hub.users.read")
def users() -> tuple[Response, int]:
    try:
        limit = int(request.args.get("limit", 50))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        raise ApiError("validation_error", "limit and offset must be integers", 422) from None
    items, total = list_hub_users(
        get_db(),
        query=request.args.get("q", ""),
        status=str(request.args.get("status") or "active"),
        limit=max(1, min(limit, 100)),
        offset=max(0, offset),
    )
    return success(
        {"users": items},
        meta={"limit": max(1, min(limit, 100)), "offset": max(0, offset), "total": total},
    )


@hub_admin_api.get("/users/<user_id>")
@hub_required("hub.users.read")
def user_show(user_id: str) -> tuple[Response, int]:
    return success({"user": get_hub_user(get_db(), user_id)})


@hub_admin_api.put("/users/<user_id>/roles")
@hub_required("hub.users.manage")
def user_roles(user_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("roles"), list):
        raise ApiError("validation_error", "roles must be a list", 422, {"field": "roles"})
    connection = get_db()
    with transaction(connection):
        assigned = set_user_role_keys(
            connection, actor["id"], user_id, [str(item) for item in payload["roles"]]
        )
        write_audit(
            connection,
            actor["id"],
            "hub.user_roles_updated",
            "user",
            user_id,
            details={"roles": [item["key"] for item in assigned]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"user": get_hub_user(connection, user_id)})


@hub_admin_api.post("/users/<user_id>/disable")
@hub_required("hub.users.manage")
def user_disable(user_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    connection = get_db()
    with transaction(connection):
        user = set_user_disabled(connection, actor["id"], user_id, True)
        write_audit(
            connection,
            actor["id"],
            "hub.user_disabled",
            "user",
            user_id,
            details={"email": user["email"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"user": user})


@hub_admin_api.post("/users/<user_id>/enable")
@hub_required("hub.users.manage")
def user_enable(user_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    connection = get_db()
    with transaction(connection):
        user = set_user_disabled(connection, actor["id"], user_id, False)
        write_audit(
            connection,
            actor["id"],
            "hub.user_enabled",
            "user",
            user_id,
            details={"email": user["email"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"user": user})


@hub_admin_api.delete("/users/<user_id>")
@hub_required("hub.users.manage")
def user_delete(user_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    connection = get_db()
    with transaction(connection):
        user = set_user_deleted(connection, actor["id"], user_id, True)
        write_audit(
            connection,
            actor["id"],
            "hub.user_deleted",
            "user",
            user_id,
            details={"email": user["email"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"user": user})


@hub_admin_api.post("/users/<user_id>/restore")
@hub_required("hub.users.manage")
def user_restore(user_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    connection = get_db()
    with transaction(connection):
        user = set_user_deleted(connection, actor["id"], user_id, False)
        write_audit(
            connection,
            actor["id"],
            "hub.user_restored",
            "user",
            user_id,
            details={"email": user["email"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"user": user})
