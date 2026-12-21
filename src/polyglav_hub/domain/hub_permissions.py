from __future__ import annotations

import re
import sqlite3
from typing import Any

from ..errors import ApiError
from .clock import new_id, now_iso

ADMIN_ROLE_ID = "0f0f0f0f-0000-4000-8000-000000000001"
MEMBER_ROLE_ID = "0f0f0f0f-0000-4000-8000-000000000002"

HUB_PERMISSIONS = (
    "hub.settings.read",
    "hub.settings.manage",
    "hub.users.read",
    "hub.users.manage",
    "hub.roles.read",
    "hub.roles.manage",
    "hub.packages.read",
    "hub.packages.manage",
    "hub.apps.install",
)

BUILTIN_ROLES: dict[str, dict[str, Any]] = {
    "administrator": {
        "id": ADMIN_ROLE_ID,
        "key": "administrator",
        "name": "Administrator",
        "description": "Full hub administration access.",
        "is_system": True,
        "permissions": frozenset(HUB_PERMISSIONS),
    },
    "member": {
        "id": MEMBER_ROLE_ID,
        "key": "member",
        "name": "Member",
        "description": "Regular hub account with no administrative permissions.",
        "is_system": True,
        "permissions": frozenset(),
    },
}

ROLE_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")


def _ensure_builtin_roles(connection: sqlite3.Connection) -> None:
    now = now_iso()
    for role in BUILTIN_ROLES.values():
        connection.execute(
            """
            INSERT INTO hub_roles (id, key, name, description, is_system, created_at, updated_at)
            VALUES (?, ?, ?, ?, 1, ?, ?)
            ON CONFLICT(key) DO NOTHING
            """,
            (role["id"], role["key"], role["name"], role["description"], now, now),
        )
        row = connection.execute(
            "SELECT id FROM hub_roles WHERE key = ?", (role["key"],)
        ).fetchone()
        if row is None:
            continue
        for permission in role["permissions"]:
            connection.execute(
                "INSERT OR IGNORE INTO hub_role_permissions (role_id, permission) VALUES (?, ?)",
                (row["id"], permission),
            )


def validate_permission_list(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ApiError("validation_error", "Permissions must be a list", 422, {"field": "permissions"})
    permissions: list[str] = []
    for item in value:
        if not isinstance(item, str) or item not in HUB_PERMISSIONS:
            raise ApiError(
                "validation_error",
                f"Unknown hub permission: {item}",
                422,
                {"field": "permissions"},
            )
        if item not in permissions:
            permissions.append(item)
    return sorted(permissions)


def validate_role_key(value: Any) -> str:
    key = str(value or "").strip().lower()
    if not ROLE_KEY_RE.fullmatch(key):
        raise ApiError(
            "validation_error",
            "Role key must be 2 to 48 lowercase letters, digits, or dashes",
            422,
            {"field": "key"},
        )
    return key


def role_dict(connection: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    permissions = [
        item["permission"]
        for item in connection.execute(
            "SELECT permission FROM hub_role_permissions WHERE role_id = ? ORDER BY permission",
            (row["id"],),
        ).fetchall()
    ]
    return {
        "id": row["id"],
        "key": row["key"],
        "name": row["name"],
        "description": row["description"],
        "is_system": bool(row["is_system"]),
        "permissions": permissions,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_hub_roles(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    _ensure_builtin_roles(connection)
    rows = connection.execute(
        "SELECT * FROM hub_roles ORDER BY is_system DESC, name ASC, key ASC"
    ).fetchall()
    return [role_dict(connection, row) for row in rows]


def get_hub_role(connection: sqlite3.Connection, role_id: str) -> dict[str, Any] | None:
    _ensure_builtin_roles(connection)
    row = connection.execute(
        "SELECT * FROM hub_roles WHERE id = ?", (role_id,)
    ).fetchone()
    return role_dict(connection, row) if row is not None else None


def get_hub_role_by_key(connection: sqlite3.Connection, key: str) -> dict[str, Any] | None:
    _ensure_builtin_roles(connection)
    row = connection.execute(
        "SELECT * FROM hub_roles WHERE key = ?", (key,)
    ).fetchone()
    return role_dict(connection, row) if row is not None else None


def require_hub_role(connection: sqlite3.Connection, role_id: str) -> dict[str, Any]:
    role = get_hub_role(connection, role_id)
    if role is None:
        raise ApiError("not_found", "Role not found", 404)
    return role


def create_hub_role(
    connection: sqlite3.Connection,
    actor_id: str | None,
    *,
    key: Any,
    name: Any,
    description: Any = "",
    permissions: Any = None,
) -> dict[str, Any]:
    _ensure_builtin_roles(connection)
    clean_key = validate_role_key(key)
    clean_name = str(name or "").strip()
    if not clean_name or len(clean_name) > 120:
        raise ApiError("validation_error", "Role name is required", 422, {"field": "name"})
    if connection.execute("SELECT 1 FROM hub_roles WHERE key = ?", (clean_key,)).fetchone():
        raise ApiError("conflict", "Role key already exists", 409, {"field": "key"})
    clean_permissions = validate_permission_list(permissions)
    role_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO hub_roles (id, key, name, description, is_system, created_at, updated_at)
        VALUES (?, ?, ?, ?, 0, ?, ?)
        """,
        (role_id, clean_key, clean_name, str(description or "").strip()[:1000], now, now),
    )
    for permission in clean_permissions:
        connection.execute(
            "INSERT INTO hub_role_permissions (role_id, permission) VALUES (?, ?)",
            (role_id, permission),
        )
    return require_hub_role(connection, role_id)


def _would_remove_last_manager(
    connection: sqlite3.Connection,
    user_id: str,
    next_permissions: set[str],
) -> bool:
    current = effective_hub_permissions(connection, user_id)
    for permission in ("hub.users.manage", "hub.roles.manage"):
        if permission not in current or permission in next_permissions:
            continue
        peers = 0
        for row in connection.execute("SELECT id FROM users").fetchall():
            other_id = str(row["id"])
            if other_id == user_id:
                continue
            if permission in effective_hub_permissions(connection, other_id):
                peers += 1
        if peers == 0:
            return True
    return False


def set_user_role_ids(
    connection: sqlite3.Connection,
    actor_id: str | None,
    user_id: str,
    role_ids: list[str],
) -> list[dict[str, Any]]:
    _ensure_builtin_roles(connection)
    if connection.execute("SELECT 1 FROM users WHERE id = ?", (user_id,)).fetchone() is None:
        raise ApiError("not_found", "User not found", 404)
    roles: list[dict[str, Any]] = []
    seen: set[str] = set()
    for role_id in role_ids:
        if role_id in seen:
            continue
        seen.add(role_id)
        roles.append(require_hub_role(connection, role_id))
    next_permissions: set[str] = set()
    for role in roles:
        next_permissions.update(role["permissions"])
    if _would_remove_last_manager(connection, user_id, next_permissions):
        raise ApiError(
            "conflict",
            "At least one user must retain user and role management permissions",
            409,
        )
    now = now_iso()
    connection.execute("DELETE FROM user_hub_roles WHERE user_id = ?", (user_id,))
    for role in roles:
        connection.execute(
            """
            INSERT INTO user_hub_roles (user_id, role_id, assigned_by, assigned_at)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, role["id"], actor_id, now),
        )
    is_admin = any(role["key"] == "administrator" for role in roles)
    connection.execute(
        "UPDATE users SET is_admin = ?, updated_at = ? WHERE id = ?",
        (1 if is_admin else 0, now, user_id),
    )
    return list_user_hub_roles(connection, user_id)


def set_user_role_keys(
    connection: sqlite3.Connection,
    actor_id: str | None,
    user_id: str,
    keys: list[str],
) -> list[dict[str, Any]]:
    roles = []
    for key in keys:
        role = get_hub_role_by_key(connection, str(key))
        if role is None:
            raise ApiError(
                "validation_error",
                f"Unknown hub role: {key}",
                422,
                {"field": "roles"},
            )
        roles.append(role["id"])
    return set_user_role_ids(connection, actor_id, user_id, roles)


def list_user_hub_roles(connection: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    _ensure_builtin_roles(connection)
    rows = connection.execute(
        """
        SELECT hub_roles.*
        FROM hub_roles
        JOIN user_hub_roles ON user_hub_roles.role_id = hub_roles.id
        WHERE user_hub_roles.user_id = ?
        ORDER BY hub_roles.is_system DESC, hub_roles.name ASC, hub_roles.key ASC
        """,
        (user_id,),
    ).fetchall()
    return [role_dict(connection, row) for row in rows]


def effective_hub_permissions(connection: sqlite3.Connection, user_id: str) -> set[str]:
    row = connection.execute(
        "SELECT is_admin FROM users WHERE id = ?", (user_id,)
    ).fetchone()
    if row is None:
        return set()
    if bool(row["is_admin"]):
        return set(HUB_PERMISSIONS)
    try:
        rows = connection.execute(
            """
            SELECT DISTINCT hub_role_permissions.permission
            FROM user_hub_roles
            JOIN hub_role_permissions ON hub_role_permissions.role_id = user_hub_roles.role_id
            WHERE user_hub_roles.user_id = ?
            """,
            (user_id,),
        ).fetchall()
    except sqlite3.OperationalError:
        return set()
    return {str(item["permission"]) for item in rows}


def hub_can(connection: sqlite3.Connection, user_id: str, permission: str) -> bool:
    if permission not in HUB_PERMISSIONS:
        return False
    return permission in effective_hub_permissions(connection, user_id)


def require_hub_permission(
    connection: sqlite3.Connection,
    user_id: str,
    permission: str,
) -> None:
    if not hub_can(connection, user_id, permission):
        raise ApiError(
            "forbidden",
            "You do not have permission to perform this action",
            403,
            {"permission": permission},
        )


def update_hub_role(
    connection: sqlite3.Connection,
    role_id: str,
    *,
    name: Any = None,
    description: Any = None,
    permissions: Any = None,
) -> dict[str, Any]:
    role = require_hub_role(connection, role_id)
    if role["is_system"]:
        raise ApiError("conflict", "System roles cannot be changed", 409)
    clean_name = role["name"]
    clean_description = role["description"]
    if name is not None:
        clean_name = str(name or "").strip()
        if not clean_name or len(clean_name) > 120:
            raise ApiError("validation_error", "Role name is required", 422, {"field": "name"})
    if description is not None:
        clean_description = str(description or "").strip()[:1000]
    clean_permissions = role["permissions"] if permissions is None else validate_permission_list(permissions)
    assigned_users = [
        str(row["user_id"])
        for row in connection.execute(
            "SELECT user_id FROM user_hub_roles WHERE role_id = ?", (role_id,)
        ).fetchall()
    ]
    other_permissions = {
        user_id: set()
        for user_id in assigned_users
    }
    for user_id in assigned_users:
        other_rows = connection.execute(
            """
            SELECT DISTINCT hub_role_permissions.permission
            FROM user_hub_roles
            JOIN hub_role_permissions ON hub_role_permissions.role_id = user_hub_roles.role_id
            WHERE user_hub_roles.user_id = ? AND user_hub_roles.role_id != ?
            """,
            (user_id, role_id),
        ).fetchall()
        other_permissions[user_id] = {str(item["permission"]) for item in other_rows}
    now = now_iso()
    connection.execute(
        "UPDATE hub_roles SET name = ?, description = ?, updated_at = ? WHERE id = ?",
        (clean_name, clean_description, now, role_id),
    )
    if permissions is not None:
        for user_id in assigned_users:
            is_legacy_admin = bool(
                connection.execute(
                    "SELECT is_admin FROM users WHERE id = ?", (user_id,)
                ).fetchone()[0]
            )
            if is_legacy_admin:
                continue
            for permission in ("hub.users.manage", "hub.roles.manage"):
                if permission in other_permissions[user_id] or permission not in clean_permissions:
                    continue
                peer_count = connection.execute(
                    """
                    SELECT COUNT(DISTINCT user_hub_roles.user_id)
                    FROM user_hub_roles
                    JOIN hub_role_permissions ON hub_role_permissions.role_id = user_hub_roles.role_id
                    WHERE hub_role_permissions.permission = ? AND user_hub_roles.user_id != ?
                      AND user_hub_roles.role_id != ?
                    """,
                    (permission, user_id, role_id),
                ).fetchone()[0]
                if peer_count == 0:
                    raise ApiError(
                        "conflict",
                        "At least one user must retain user and role management permissions",
                        409,
                    )
        connection.execute("DELETE FROM hub_role_permissions WHERE role_id = ?", (role_id,))
        for permission in clean_permissions:
            connection.execute(
                "INSERT INTO hub_role_permissions (role_id, permission) VALUES (?, ?)",
                (role_id, permission),
            )
    return require_hub_role(connection, role_id)


def delete_hub_role(connection: sqlite3.Connection, role_id: str) -> None:
    role = require_hub_role(connection, role_id)
    if role["is_system"]:
        raise ApiError("conflict", "System roles cannot be deleted", 409)
    assigned = connection.execute(
        "SELECT COUNT(*) FROM user_hub_roles WHERE role_id = ?", (role_id,)
    ).fetchone()[0]
    if assigned:
        raise ApiError("conflict", "Role is assigned to users", 409)
    connection.execute("DELETE FROM hub_role_permissions WHERE role_id = ?", (role_id,))
    connection.execute("DELETE FROM hub_roles WHERE id = ?", (role_id,))


def assign_default_hub_roles(connection: sqlite3.Connection, user_id: str, *, is_admin: bool) -> None:
    try:
        _ensure_builtin_roles(connection)
    except sqlite3.OperationalError:
        return
    now = now_iso()
    connection.execute(
        "INSERT OR IGNORE INTO user_hub_roles (user_id, role_id, assigned_at) VALUES (?, ?, ?)",
        (user_id, MEMBER_ROLE_ID, now),
    )
    if is_admin:
        connection.execute(
            "INSERT OR IGNORE INTO user_hub_roles (user_id, role_id, assigned_at) VALUES (?, ?, ?)",
            (user_id, ADMIN_ROLE_ID, now),
        )


def set_builtin_administrator(
    connection: sqlite3.Connection,
    actor_id: str | None,
    user_id: str,
    enabled: bool,
) -> None:
    current_roles = list_user_hub_roles(connection, user_id)
    role_ids = [
        role["id"]
        for role in current_roles
        if enabled or role["key"] != "administrator"
    ]
    if enabled:
        admin_role = get_hub_role_by_key(connection, "administrator")
        if admin_role is None:
            raise ApiError("not_found", "Administrator role not found", 404)
        role_ids.append(admin_role["id"])
    elif not any(
        role["key"] != "administrator" for role in current_roles
    ):
        member_role = get_hub_role_by_key(connection, "member")
        if member_role is not None:
            role_ids.append(member_role["id"])
    set_user_role_ids(connection, actor_id, user_id, role_ids)
