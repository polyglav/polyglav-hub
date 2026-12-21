from __future__ import annotations

import re
import sqlite3
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash

from ..errors import ApiError
from .clock import new_id, now_iso

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_EMAIL_LENGTH = 254
MAX_DISPLAY_NAME_LENGTH = 80


def normalize_email(value: Any) -> str:
    return str(value or "").strip().lower()


def validate_email(value: Any) -> str:
    email = normalize_email(value)
    if not email or len(email) > MAX_EMAIL_LENGTH or not EMAIL_RE.fullmatch(email):
        raise ApiError(
            "validation_error",
            "A valid email is required",
            422,
            {"field": "email"},
        )
    return email


def validate_display_name(value: Any) -> str:
    name = str(value or "").strip()
    if not name or len(name) > MAX_DISPLAY_NAME_LENGTH:
        raise ApiError(
            "validation_error",
            f"Display name must be 1 to {MAX_DISPLAY_NAME_LENGTH} characters",
            422,
            {"field": "display_name"},
        )
    return name


def validate_password(password: Any, min_length: int = 10) -> str:
    if not isinstance(password, str):
        raise ApiError(
            "validation_error",
            "Password is required",
            422,
            {"field": "password"},
        )
    if len(password) < min_length:
        raise ApiError(
            "validation_error",
            f"Password must be at least {min_length} characters",
            422,
            {"field": "password"},
        )
    if len(password) > 512:
        raise ApiError(
            "validation_error",
            "Password is too long",
            422,
            {"field": "password"},
        )
    return password


def hash_password(password: str) -> str:
    return generate_password_hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    return check_password_hash(password_hash, password)


def user_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    keys = row.keys()
    return {
        "id": row["id"],
        "email": row["email"],
        "display_name": row["display_name"],
        "is_admin": bool(row["is_admin"]),
        "disabled_at": row["disabled_at"] if "disabled_at" in keys else None,
        "deleted_at": row["deleted_at"] if "deleted_at" in keys else None,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def get_user(connection: sqlite3.Connection, user_id: str) -> sqlite3.Row | None:
    return connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def require_user(connection: sqlite3.Connection, user_id: str) -> sqlite3.Row:
    row = get_user(connection, user_id)
    if row is None:
        raise ApiError("not_found", "User not found", 404)
    return row


def get_user_by_email(connection: sqlite3.Connection, email: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM users WHERE email = ?",
        (normalize_email(email),),
    ).fetchone()


def count_users(connection: sqlite3.Connection) -> int:
    return int(connection.execute("SELECT COUNT(*) FROM users").fetchone()[0])


def create_user(
    connection: sqlite3.Connection,
    email: str,
    display_name: str,
    password: str,
    *,
    is_admin: bool = False,
    min_password_length: int = 10,
) -> dict[str, Any]:
    clean_email = validate_email(email)
    clean_name = validate_display_name(display_name)
    validate_password(password, min_password_length)
    if get_user_by_email(connection, clean_email) is not None:
        raise ApiError(
            "conflict",
            "An account with this email already exists",
            409,
            {"field": "email"},
        )
    user_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO users
            (id, email, display_name, password_hash, is_admin, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            user_id,
            clean_email,
            clean_name,
            hash_password(password),
            1 if is_admin else 0,
            now,
            now,
        ),
    )
    from .hub_permissions import assign_default_hub_roles

    assign_default_hub_roles(connection, user_id, is_admin=is_admin)
    return user_dict(get_user(connection, user_id)) or {}


def authenticate(
    connection: sqlite3.Connection,
    email: str,
    password: str,
) -> dict[str, Any] | None:
    row = get_user_by_email(connection, email)
    if row is None:
        return None
    if "disabled_at" in row.keys() and row["disabled_at"] is not None:
        return None
    if "deleted_at" in row.keys() and row["deleted_at"] is not None:
        return None
    if not verify_password(row["password_hash"], password):
        return None
    return user_dict(row)


def update_user_profile(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    display_name: Any = None,
    email: Any = None,
) -> dict[str, Any]:
    row = require_user(connection, user_id)
    clean_name = row["display_name"]
    clean_email = row["email"]
    if display_name is not None:
        clean_name = validate_display_name(display_name)
    if email is not None:
        clean_email = validate_email(email)
        existing = get_user_by_email(connection, clean_email)
        if existing is not None and existing["id"] != user_id:
            raise ApiError(
                "conflict",
                "An account with this email already exists",
                409,
                {"field": "email"},
            )
    connection.execute(
        "UPDATE users SET display_name = ?, email = ?, updated_at = ? WHERE id = ?",
        (clean_name, clean_email, now_iso(), user_id),
    )
    return user_dict(get_user(connection, user_id)) or {}


def change_password(
    connection: sqlite3.Connection,
    user_id: str,
    current_password: Any,
    new_password: Any,
    *,
    min_password_length: int = 10,
) -> dict[str, Any]:
    row = require_user(connection, user_id)
    if not isinstance(current_password, str) or not verify_password(
        row["password_hash"], current_password
    ):
        raise ApiError(
            "validation_error",
            "Current password is incorrect",
            422,
            {"field": "current_password"},
        )
    validate_password(new_password, min_password_length)
    connection.execute(
        "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
        (hash_password(new_password), now_iso(), user_id),
    )
    return user_dict(get_user(connection, user_id)) or {}


def list_administrators(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = connection.execute(
        "SELECT * FROM users WHERE is_admin = 1 ORDER BY created_at ASC, id ASC"
    ).fetchall()
    return [user_dict(row) or {} for row in rows]


def set_administrator(
    connection: sqlite3.Connection,
    actor_id: str,
    user_id: str,
    is_admin: bool,
) -> dict[str, Any]:
    target = require_user(connection, user_id)
    current = bool(target["is_admin"])
    if is_admin:
        if current:
            raise ApiError("conflict", "User is already an administrator", 409)
    else:
        if user_id == actor_id:
            raise ApiError(
                "conflict",
                "You cannot remove your own administrator access",
                409,
            )
        if not current:
            raise ApiError("conflict", "User is not an administrator", 409)
        count = int(
            connection.execute(
                "SELECT COUNT(*) FROM users WHERE is_admin = 1"
            ).fetchone()[0]
        )
        if count <= 1:
            raise ApiError("conflict", "At least one administrator is required", 409)
    from .hub_permissions import set_builtin_administrator

    set_builtin_administrator(connection, actor_id, user_id, is_admin)
    return user_dict(get_user(connection, user_id)) or {}
