from __future__ import annotations

import sqlite3
from typing import Any

from ..errors import ApiError
from .apps import ROLES, app_dict, get_membership, membership_dict, require_app

PERMISSIONS = (
    "app.read",
    "app.write",
    "app.manage",
    "app.members.read",
    "app.members.manage",
    "app.invite",
    "app.settings.manage",
    "app.delete",
    "app.export",
    "content.read",
    "content.write",
    "comments.write",
)

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "owner": frozenset(PERMISSIONS),
    "admin": frozenset(
        {
            "app.read",
            "app.write",
            "app.manage",
            "app.members.read",
            "app.members.manage",
            "app.invite",
            "app.settings.manage",
            "app.export",
            "content.read",
            "content.write",
            "comments.write",
        }
    ),
    "member": frozenset(
        {
            "app.read",
            "app.write",
            "app.members.read",
            "content.read",
            "content.write",
            "comments.write",
        }
    ),
    "guest": frozenset({"app.read", "content.read"}),
}


def can(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


def require_permission(role: str, permission: str) -> None:
    if role not in ROLES:
        raise ApiError("forbidden", "Unknown app role", 403)
    if not can(role, permission):
        raise ApiError(
            "forbidden",
            "You do not have permission to perform this action",
            403,
            {"permission": permission},
        )


def app_access(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    permission: str = "app.read",
) -> tuple[dict[str, Any], dict[str, Any]]:
    app_row = require_app(connection, app_id)
    membership = get_membership(connection, app_id, user_id)
    if membership is None:
        raise ApiError("forbidden", "You do not have access to this app", 403)
    role = membership["role"]
    if role not in ROLES:
        raise ApiError("forbidden", "Unknown app role", 403)
    from .app_visibility import is_app_visible

    if not is_app_visible(connection, app_id, user_id) and not can(
        role, "app.settings.manage"
    ):
        raise ApiError("not_found", "App not found", 404)
    require_permission(role, permission)
    return app_dict(app_row) or {}, membership_dict(membership) or {}
