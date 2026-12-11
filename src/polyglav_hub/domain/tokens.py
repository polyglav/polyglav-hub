from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from typing import Any

from ..errors import ApiError
from .clock import new_id, now_iso

TOKEN_MARKER = "pgh_"
_SCOPE_RE = re.compile(r"^[a-z0-9][a-z0-9._*-]{0,63}$")


def hash_api_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def validate_token_name(value: Any) -> str:
    name = str(value or "").strip()
    if not name or len(name) > 80:
        raise ApiError(
            "validation_error",
            "Token name must be 1 to 80 characters",
            422,
            {"field": "name"},
        )
    return name


def normalize_scopes(value: Any) -> list[str]:
    if value is None:
        return ["*"]
    if not isinstance(value, list) or not value:
        raise ApiError(
            "validation_error",
            "Scopes must be a non-empty list",
            422,
            {"field": "scopes"},
        )
    cleaned: list[str] = []
    for scope in value:
        if not isinstance(scope, str) or not _SCOPE_RE.fullmatch(scope):
            raise ApiError(
                "validation_error",
                "Invalid scope",
                422,
                {"field": "scopes"},
            )
        cleaned.append(scope)
    return sorted(set(cleaned))


def normalize_expiry(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ApiError(
            "validation_error",
            "Expiry must be an ISO-8601 timestamp",
            422,
            {"field": "expires_at"},
        )
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ApiError(
            "validation_error",
            "Expiry must be an ISO-8601 timestamp",
            422,
            {"field": "expires_at"},
        ) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if parsed <= datetime.now(timezone.utc):
        raise ApiError(
            "validation_error",
            "Expiry must be in the future",
            422,
            {"field": "expires_at"},
        )
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def token_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    try:
        scopes = json.loads(row["scopes"])
    except (TypeError, ValueError):
        scopes = []
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "name": row["name"],
        "token_prefix": row["token_prefix"],
        "scopes": scopes,
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "last_used_at": row["last_used_at"],
        "revoked_at": row["revoked_at"],
    }


def get_token_row(connection: sqlite3.Connection, token_id: str) -> sqlite3.Row | None:
    return connection.execute("SELECT * FROM api_tokens WHERE id = ?", (token_id,)).fetchone()


def create_token(
    connection: sqlite3.Connection,
    user_id: str,
    name: Any,
    *,
    scopes: Any = None,
    expires_at: Any = None,
) -> tuple[dict[str, Any], str]:
    clean_name = validate_token_name(name)
    clean_scopes = normalize_scopes(scopes)
    clean_expiry = normalize_expiry(expires_at)
    raw_token = TOKEN_MARKER + secrets.token_urlsafe(32)
    token_id = new_id()
    connection.execute(
        """
        INSERT INTO api_tokens
            (id, user_id, name, token_prefix, token_hash, scopes, created_at, expires_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            token_id,
            user_id,
            clean_name,
            raw_token[:12],
            hash_api_token(raw_token),
            json.dumps(clean_scopes),
            now_iso(),
            clean_expiry,
        ),
    )
    return token_dict(get_token_row(connection, token_id)) or {}, raw_token


def list_tokens(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    include_revoked: bool = False,
) -> list[dict[str, Any]]:
    query = "SELECT * FROM api_tokens WHERE user_id = ?"
    if not include_revoked:
        query += " AND revoked_at IS NULL"
    query += " ORDER BY created_at DESC, id DESC"
    rows = connection.execute(query, (user_id,)).fetchall()
    return [token_dict(row) or {} for row in rows]


def revoke_token(
    connection: sqlite3.Connection,
    user_id: str,
    token_id: str,
    *,
    revoked_at: str | None = None,
) -> dict[str, Any]:
    row = get_token_row(connection, token_id)
    if row is None or row["user_id"] != user_id:
        raise ApiError("not_found", "Token not found", 404)
    if row["revoked_at"] is not None:
        raise ApiError("conflict", "Token is already revoked", 409)
    connection.execute(
        "UPDATE api_tokens SET revoked_at = ? WHERE id = ?",
        (revoked_at or now_iso(), token_id),
    )
    return token_dict(get_token_row(connection, token_id)) or {}


def resolve_token(connection: sqlite3.Connection, raw_token: str) -> dict[str, Any] | None:
    if not raw_token:
        return None
    row = connection.execute(
        "SELECT * FROM api_tokens WHERE token_hash = ?",
        (hash_api_token(raw_token),),
    ).fetchone()
    if row is None or row["revoked_at"] is not None:
        return None
    if row["expires_at"] is not None:
        try:
            expires = datetime.fromisoformat(row["expires_at"])
        except ValueError:
            return None
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if expires <= datetime.now(timezone.utc):
            return None
    connection.execute(
        "UPDATE api_tokens SET last_used_at = ? WHERE id = ?",
        (now_iso(), row["id"]),
    )
    row = get_token_row(connection, row["id"])
    return token_dict(row)
