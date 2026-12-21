from __future__ import annotations

import sqlite3
from typing import Any

from ..errors import ApiError
from .clock import now_iso
from .hub_permissions import effective_hub_permissions, list_user_hub_roles
from .users import require_user, user_dict


def hub_user_dict(connection: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    data = user_dict(row) or {}
    data["roles"] = [
        {"id": role["id"], "key": role["key"], "name": role["name"]}
        for role in list_user_hub_roles(connection, str(row["id"]))
    ]
    return data


def list_hub_users(
    connection: sqlite3.Connection,
    *,
    query: str = "",
    status: str = "active",
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict[str, Any]], int]:
    clean = str(query or "").strip().lower()
    clauses: list[str] = []
    params: list[Any] = []
    if status == "deleted":
        clauses.append("deleted_at IS NOT NULL")
    elif status == "all":
        pass
    elif status == "active":
        clauses.append("deleted_at IS NULL")
    else:
        raise ApiError("validation_error", "Unknown user status filter", 422, {"field": "status"})
    if clean:
        clauses.append("(lower(email) LIKE ? OR lower(display_name) LIKE ?)")
        like = f"%{clean}%"
        params.extend([like, like])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = int(
        connection.execute(f"SELECT COUNT(*) FROM users{where}", params).fetchone()[0]
    )
    rows = connection.execute(
        f"SELECT * FROM users{where} ORDER BY created_at ASC, email ASC LIMIT ? OFFSET ?",
        (*params, max(1, min(int(limit), 100)), max(0, int(offset))),
    ).fetchall()
    return [hub_user_dict(connection, row) for row in rows], total


def get_hub_user(connection: sqlite3.Connection, user_id: str) -> dict[str, Any]:
    return hub_user_dict(connection, require_user(connection, user_id))


def set_user_disabled(
    connection: sqlite3.Connection,
    actor_id: str,
    user_id: str,
    disabled: bool,
) -> dict[str, Any]:
    if not isinstance(disabled, bool):
        raise ApiError("validation_error", "disabled must be a boolean", 422)
    target = require_user(connection, user_id)
    if "deleted_at" in target.keys() and target["deleted_at"] is not None:
        raise ApiError("conflict", "User is deleted", 409)
    if disabled and user_id == actor_id:
        raise ApiError("conflict", "You cannot disable your own account", 409)
    currently_disabled = bool(target["disabled_at"]) if "disabled_at" in target.keys() else False
    if disabled == currently_disabled:
        raise ApiError(
            "conflict",
            "User is already disabled" if disabled else "User is already enabled",
            409,
        )
    if disabled:
        permissions = effective_hub_permissions(connection, user_id)
        for permission in ("hub.users.manage", "hub.roles.manage"):
            if permission not in permissions:
                continue
            peers = 0
            for row in connection.execute(
                "SELECT id FROM users WHERE disabled_at IS NULL AND id != ?", (user_id,)
            ).fetchall():
                if permission in effective_hub_permissions(connection, str(row["id"])):
                    peers += 1
            if peers == 0:
                raise ApiError(
                    "conflict",
                    "At least one active user must retain user and role management permissions",
                    409,
                )
    now = now_iso()
    if disabled:
        connection.execute(
            "UPDATE users SET disabled_at = ?, disabled_by = ?, updated_at = ? WHERE id = ?",
            (now, actor_id, now, user_id),
        )
        connection.execute(
            "UPDATE user_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (now, user_id),
        )
    else:
        connection.execute(
            "UPDATE users SET disabled_at = NULL, disabled_by = NULL, updated_at = ? WHERE id = ?",
            (now, user_id),
        )
    return get_hub_user(connection, user_id)


def set_user_deleted(
    connection: sqlite3.Connection,
    actor_id: str,
    user_id: str,
    deleted: bool,
) -> dict[str, Any]:
    if not isinstance(deleted, bool):
        raise ApiError("validation_error", "deleted must be a boolean", 422)
    target = require_user(connection, user_id)
    if deleted and user_id == actor_id:
        raise ApiError("conflict", "You cannot delete your own account", 409)
    currently_deleted = bool(target["deleted_at"]) if "deleted_at" in target.keys() else False
    if deleted == currently_deleted:
        raise ApiError(
            "conflict",
            "User is already deleted" if deleted else "User is already active",
            409,
        )
    if deleted:
        permissions = effective_hub_permissions(connection, user_id)
        for permission in ("hub.users.manage", "hub.roles.manage"):
            if permission not in permissions:
                continue
            peers = 0
            for row in connection.execute(
                "SELECT id FROM users WHERE disabled_at IS NULL AND deleted_at IS NULL AND id != ?",
                (user_id,),
            ).fetchall():
                if permission in effective_hub_permissions(connection, str(row["id"])):
                    peers += 1
            if peers == 0:
                raise ApiError(
                    "conflict",
                    "At least one active user must retain user and role management permissions",
                    409,
                )
    now = now_iso()
    if deleted:
        connection.execute(
            "UPDATE users SET deleted_at = ?, deleted_by = ?, updated_at = ? WHERE id = ?",
            (now, actor_id, now, user_id),
        )
        connection.execute(
            "UPDATE user_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (now, user_id),
        )
    else:
        connection.execute(
            "UPDATE users SET deleted_at = NULL, deleted_by = NULL, updated_at = ? WHERE id = ?",
            (now, user_id),
        )
    return get_hub_user(connection, user_id)
