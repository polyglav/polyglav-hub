from __future__ import annotations

import sqlite3
from typing import Any

from ..errors import ApiError
from .apps import get_membership, require_app
from .notifications import create_notification
from .users import get_user
from .clock import new_id, now_iso


def validate_request_message(value: Any) -> str:
    message = str(value or "").strip()
    if len(message) > 1000:
        raise ApiError(
            "validation_error",
            "Message must be at most 1000 characters",
            422,
            {"field": "message"},
        )
    return message


def access_request_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "user_id": row["user_id"],
        "message": row["message"],
        "status": row["status"],
        "created_at": row["created_at"],
        "decided_at": row["decided_at"],
        "decided_by": row["decided_by"],
    }


def get_access_request_row(
    connection: sqlite3.Connection,
    request_id: str,
) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM app_access_requests WHERE id = ?",
        (request_id,),
    ).fetchone()


def request_app_access(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    message: Any = "",
) -> dict[str, Any]:
    app_row = require_app(connection, app_id)
    if get_membership(connection, app_id, user_id) is not None:
        raise ApiError("conflict", "You are already a member of this app", 409)
    if app_row["join_policy"] == "open":
        raise ApiError(
            "conflict",
            "This app accepts direct joins",
            409,
            {"join_policy": "open"},
        )
    clean_message = validate_request_message(message)
    pending = connection.execute(
        """
        SELECT 1 FROM app_access_requests
        WHERE app_id = ? AND user_id = ? AND status = 'pending'
        """,
        (app_id, user_id),
    ).fetchone()
    if pending is not None:
        raise ApiError("conflict", "A pending access request already exists", 409)
    request_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO app_access_requests
            (id, app_id, user_id, message, status, created_at)
        VALUES (?, ?, ?, ?, 'pending', ?)
        """,
        (request_id, app_id, user_id, clean_message, now),
    )
    requester = get_user(connection, user_id)
    managers = connection.execute(
        "SELECT user_id FROM memberships WHERE app_id = ? AND role IN ('owner', 'admin') ORDER BY user_id",
        (app_id,),
    ).fetchall()
    for manager in managers:
        create_notification(
            connection,
            manager["user_id"],
            "access_request.created",
            f"Access request for {app_row['name']}",
            body=f"{requester['display_name']} ({requester['email']}) requested access.",
            url=f"/a/{app_row['slug']}/access?tab=requests",
            app_id=app_id,
            actor_id=user_id,
            entity_type="app_access_request",
            entity_id=request_id,
        )
    return access_request_dict(get_access_request_row(connection, request_id)) or {}


def list_app_access_requests(
    connection: sqlite3.Connection,
    app_id: str,
    *,
    status: str | None = None,
) -> list[dict[str, Any]]:
    require_app(connection, app_id)
    query = "SELECT * FROM app_access_requests WHERE app_id = ?"
    params: list[Any] = [app_id]
    if status is not None:
        if status not in {"pending", "approved", "denied", "cancelled"}:
            raise ApiError(
                "validation_error",
                "Status must be pending, approved, denied, or cancelled",
                422,
                {"field": "status"},
            )
        query += " AND status = ?"
        params.append(status)
    query += " ORDER BY created_at DESC, id DESC"
    rows = connection.execute(query, params).fetchall()
    return [access_request_dict(row) or {} for row in rows]


def list_user_access_requests(
    connection: sqlite3.Connection,
    user_id: str,
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT * FROM app_access_requests
        WHERE user_id = ?
        ORDER BY created_at DESC, id DESC
        """,
        (user_id,),
    ).fetchall()
    return [access_request_dict(row) or {} for row in rows]


def _require_pending_request(
    connection: sqlite3.Connection,
    app_id: str,
    request_id: str,
) -> sqlite3.Row:
    require_app(connection, app_id)
    row = get_access_request_row(connection, request_id)
    if row is None or row["app_id"] != app_id:
        raise ApiError("not_found", "Access request not found", 404)
    if row["status"] != "pending":
        raise ApiError("conflict", "Access request has already been decided", 409)
    return row


def approve_access_request(
    connection: sqlite3.Connection,
    app_id: str,
    request_id: str,
    actor_id: str,
) -> dict[str, Any]:
    row = _require_pending_request(connection, app_id, request_id)
    if get_membership(connection, app_id, row["user_id"]) is not None:
        raise ApiError("conflict", "The requester is already a member", 409)
    now = now_iso()
    connection.execute(
        """
        INSERT INTO memberships (app_id, user_id, role, created_at, updated_at)
        VALUES (?, ?, 'member', ?, ?)
        """,
        (app_id, row["user_id"], now, now),
    )
    connection.execute(
        """
        UPDATE app_access_requests
        SET status = 'approved', decided_at = ?, decided_by = ?
        WHERE id = ?
        """,
        (now, actor_id, request_id),
    )
    app_row = require_app(connection, app_id)
    create_notification(
        connection,
        row["user_id"],
        "access_request.approved",
        f"Access approved for {app_row['name']}",
        body="You are now a member of this app.",
        url=f"/a/{app_row['slug']}",
        app_id=app_id,
        actor_id=actor_id,
        entity_type="app_access_request",
        entity_id=request_id,
    )
    return access_request_dict(get_access_request_row(connection, request_id)) or {}


def deny_access_request(
    connection: sqlite3.Connection,
    app_id: str,
    request_id: str,
    actor_id: str,
) -> dict[str, Any]:
    row = _require_pending_request(connection, app_id, request_id)
    now = now_iso()
    connection.execute(
        """
        UPDATE app_access_requests
        SET status = 'denied', decided_at = ?, decided_by = ?
        WHERE id = ?
        """,
        (now, actor_id, request_id),
    )
    app_row = require_app(connection, app_id)
    create_notification(
        connection,
        row["user_id"],
        "access_request.denied",
        f"Access request denied for {app_row['name']}",
        url="/apps",
        app_id=app_id,
        actor_id=actor_id,
        entity_type="app_access_request",
        entity_id=request_id,
    )
    return access_request_dict(get_access_request_row(connection, request_id)) or {}


def cancel_access_request(
    connection: sqlite3.Connection,
    app_id: str,
    request_id: str,
    user_id: str,
) -> dict[str, Any]:
    row = _require_pending_request(connection, app_id, request_id)
    if row["user_id"] != user_id:
        raise ApiError("forbidden", "You can only cancel your own access request", 403)
    now = now_iso()
    connection.execute(
        """
        UPDATE app_access_requests
        SET status = 'cancelled', decided_at = ?, decided_by = ?
        WHERE id = ?
        """,
        (now, user_id, request_id),
    )
    return access_request_dict(get_access_request_row(connection, request_id)) or {}
