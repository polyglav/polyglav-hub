from __future__ import annotations

import hashlib
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from ..errors import ApiError
from .apps import (
    app_dict,
    get_membership,
    membership_dict,
    require_app,
)
from .clock import new_id, now_iso
from .users import get_user_by_email, normalize_email, validate_email

INVITE_ROLES = ("admin", "member", "guest")


def hash_invite_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def validate_invite_role(value: Any) -> str:
    role = str(value or "").strip()
    if role not in INVITE_ROLES:
        raise ApiError(
            "validation_error",
            "Invitation role must be admin, member, or guest",
            422,
            {"field": "role"},
        )
    return role


def _now_value(now: str | None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    parsed = datetime.fromisoformat(now)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def invitation_dict(row: sqlite3.Row | None, *, now: str | None = None) -> dict[str, Any] | None:
    if row is None:
        return None
    current = _now_value(now)
    expires = datetime.fromisoformat(row["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if row["accepted_at"] is not None:
        status = "accepted"
    elif row["revoked_at"] is not None:
        status = "revoked"
    elif expires <= current:
        status = "expired"
    else:
        status = "pending"
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "email": row["email"],
        "role": row["role"],
        "invited_by": row["invited_by"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "accepted_at": row["accepted_at"],
        "accepted_by": row["accepted_by"],
        "revoked_at": row["revoked_at"],
        "status": status,
    }


def get_invitation_row(connection: sqlite3.Connection, invitation_id: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM invitations WHERE id = ?",
        (invitation_id,),
    ).fetchone()


def create_invitation(
    connection: sqlite3.Connection,
    app_id: str,
    inviter_id: str,
    email: Any,
    role: Any,
    *,
    base_url: str = "",
    lifetime_days: int = 7,
    now: str | None = None,
) -> tuple[dict[str, Any], str, str]:
    require_app(connection, app_id)
    clean_email = validate_email(email)
    clean_role = validate_invite_role(role)
    current = _now_value(now)
    current_iso = current.isoformat(timespec="seconds")
    expires_iso = (current + timedelta(days=max(1, int(lifetime_days)))).isoformat(
        timespec="seconds"
    )
    existing_user = get_user_by_email(connection, clean_email)
    if existing_user is not None and get_membership(
        connection, app_id, existing_user["id"]
    ) is not None:
        raise ApiError(
            "conflict",
            "This email already belongs to an app member",
            409,
            {"field": "email"},
        )
    pending = connection.execute(
        """
        SELECT 1 FROM invitations
        WHERE app_id = ? AND email = ? AND accepted_at IS NULL
          AND revoked_at IS NULL AND expires_at > ?
        """,
        (app_id, clean_email, current_iso),
    ).fetchone()
    if pending is not None:
        raise ApiError(
            "conflict",
            "A pending invitation already exists for this email",
            409,
            {"field": "email"},
        )
    raw_token = secrets.token_urlsafe(32)
    invitation_id = new_id()
    connection.execute(
        """
        INSERT INTO invitations
            (id, app_id, email, role, invited_by, token_hash, expires_at, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            invitation_id,
            app_id,
            clean_email,
            clean_role,
            inviter_id,
            hash_invite_token(raw_token),
            expires_iso,
            current_iso,
        ),
    )
    record = invitation_dict(get_invitation_row(connection, invitation_id), now=current_iso)
    base = str(base_url or "").rstrip("/")
    invite_url = f"{base}/invite/{raw_token}" if base else f"/invite/{raw_token}"
    return record or {}, raw_token, invite_url


def list_invitations(
    connection: sqlite3.Connection,
    app_id: str,
    *,
    pending_only: bool = False,
    now: str | None = None,
) -> list[dict[str, Any]]:
    require_app(connection, app_id)
    current_iso = _now_value(now).isoformat(timespec="seconds")
    query = "SELECT * FROM invitations WHERE app_id = ?"
    params: list[Any] = [app_id]
    if pending_only:
        query += " AND accepted_at IS NULL AND revoked_at IS NULL AND expires_at > ?"
        params.append(current_iso)
    query += " ORDER BY created_at DESC, id DESC"
    rows = connection.execute(query, params).fetchall()
    return [invitation_dict(row, now=current_iso) or {} for row in rows]


def revoke_invitation(
    connection: sqlite3.Connection,
    app_id: str,
    invitation_id: str,
    *,
    revoked_at: str | None = None,
) -> dict[str, Any]:
    require_app(connection, app_id)
    row = get_invitation_row(connection, invitation_id)
    if row is None or row["app_id"] != app_id:
        raise ApiError("not_found", "Invitation not found", 404)
    if row["accepted_at"] is not None:
        raise ApiError("conflict", "Invitation has already been accepted", 409)
    if row["revoked_at"] is not None:
        raise ApiError("conflict", "Invitation is already revoked", 409)
    now = revoked_at or now_iso()
    connection.execute(
        "UPDATE invitations SET revoked_at = ? WHERE id = ?",
        (now, invitation_id),
    )
    return invitation_dict(get_invitation_row(connection, invitation_id), now=now) or {}


def preview_invitation(
    connection: sqlite3.Connection,
    raw_token: str,
    *,
    now: str | None = None,
) -> dict[str, Any]:
    if not raw_token:
        raise ApiError("not_found", "Invitation not found", 404)
    row = connection.execute(
        "SELECT * FROM invitations WHERE token_hash = ?",
        (hash_invite_token(raw_token),),
    ).fetchone()
    if row is None:
        raise ApiError("not_found", "Invitation not found", 404)
    app_row = connection.execute(
        "SELECT id, name, slug FROM apps WHERE id = ? AND disabled_at IS NULL",
        (row["app_id"],),
    ).fetchone()
    if app_row is None:
        raise ApiError("not_found", "Invitation not found", 404)
    record = invitation_dict(row, now=now) or {}
    return {
        "app": {"id": app_row["id"], "name": app_row["name"], "slug": app_row["slug"]},
        "email": record["email"],
        "role": record["role"],
        "status": record["status"],
        "expires_at": record["expires_at"],
    }


def accept_invitation(
    connection: sqlite3.Connection,
    raw_token: str,
    user_id: str,
    *,
    now: str | None = None,
) -> dict[str, Any]:
    if not raw_token:
        raise ApiError("not_found", "Invitation not found", 404)
    row = connection.execute(
        "SELECT * FROM invitations WHERE token_hash = ?",
        (hash_invite_token(raw_token),),
    ).fetchone()
    if row is None:
        raise ApiError("not_found", "Invitation not found", 404)
    current = _now_value(now)
    current_iso = current.isoformat(timespec="seconds")
    if row["revoked_at"] is not None:
        raise ApiError("conflict", "Invitation is no longer valid", 409)
    if row["accepted_at"] is not None:
        raise ApiError("conflict", "Invitation has already been accepted", 409)
    expires = datetime.fromisoformat(row["expires_at"])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= current:
        raise ApiError("conflict", "Invitation has expired", 409)
    user_row = get_user_by_email(connection, row["email"])
    from .users import require_user

    user = require_user(connection, user_id)
    if normalize_email(user["email"]) != normalize_email(row["email"]):
        raise ApiError(
            "forbidden",
            "This invitation was issued for a different email",
            403,
        )
    if user_row is not None and user_row["id"] != user_id:
        raise ApiError("conflict", "Invitation email does not match this account", 409)
    app_row = require_app(connection, row["app_id"])
    if get_membership(connection, row["app_id"], user_id) is not None:
        raise ApiError("conflict", "You are already a member of this app", 409)
    membership_id_now = current_iso
    connection.execute(
        """
        INSERT INTO memberships (app_id, user_id, role, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (row["app_id"], user_id, row["role"], membership_id_now, membership_id_now),
    )
    connection.execute(
        "UPDATE invitations SET accepted_at = ?, accepted_by = ? WHERE id = ?",
        (current_iso, user_id, row["id"]),
    )
    membership = get_membership(connection, row["app_id"], user_id)
    app_data = app_dict(app_row) or {}
    app_data["role"] = row["role"]
    if row["invited_by"] and row["invited_by"] != user_id:
        from .notifications import create_notification

        create_notification(
            connection,
            row["invited_by"],
            "invitation.accepted",
            f"Invitation accepted for {app_row['name']}",
            body=f"{user['display_name']} ({user['email']}) accepted the invitation.",
            url=f"/a/{app_row['slug']}/access?tab=people",
            app_id=row["app_id"],
            actor_id=user_id,
            entity_type="invitation",
            entity_id=row["id"],
        )
    return {
        "app": app_data,
        "membership": membership_dict(membership) or {},
        "invitation": invitation_dict(get_invitation_row(connection, row["id"]), now=current_iso)
        or {},
    }
