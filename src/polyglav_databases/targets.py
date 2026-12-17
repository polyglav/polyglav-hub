from __future__ import annotations

import sqlite3
from typing import Any

from polyglav_hub.domain.apps import get_membership
from polyglav_hub.errors import ApiError

from . import services

COMMENT_TARGET = "databases.record"


def _record_exists(connection: sqlite3.Connection, app_id: str, record_id: str) -> bool:
    return services.get_record_row(connection, app_id, record_id) is not None


def _record_access(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    user_id: str,
) -> bool:
    return get_membership(connection, app_id, user_id) is not None


def _validate_anchor(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    anchor: dict[str, Any],
) -> dict[str, Any]:
    row = services.require_record(connection, app_id, record_id)
    allowed = {"field"}
    unexpected = sorted(key for key in anchor if key not in allowed)
    if unexpected:
        raise ApiError("validation_error", "Unsupported record anchor", 422, {"fields": unexpected})
    if "field" not in anchor:
        return {}
    key = str(anchor.get("field") or "").strip()
    if not key:
        raise ApiError("validation_error", "Field anchor requires a field key", 422)
    exists = connection.execute(
        """
        SELECT 1 FROM database_attributes
        WHERE app_id = ? AND database_id = ? AND key = ?
        """,
        (app_id, row["database_id"], key),
    ).fetchone()
    if exists is None:
        raise ApiError("validation_error", "Anchor field not found", 422)
    return {"field": key}


def record_comment_target() -> dict[str, Any]:
    def title(connection: sqlite3.Connection, app_id: str, target_id: str) -> str:
        return str(services.require_record(connection, app_id, target_id)["title"])

    def url(connection: sqlite3.Connection, app_id: str, target_id: str) -> str:
        row = services.require_record(connection, app_id, target_id)
        app_row = connection.execute(
            "SELECT slug FROM apps WHERE id = ? AND disabled_at IS NULL", (app_id,)
        ).fetchone()
        if app_row is None:
            raise ApiError("not_found", "App not found", 404)
        return (
            f"/a/{app_row['slug']}/databases/{row['database_id']}/records/{target_id}"
        )

    return {
        "key": COMMENT_TARGET,
        "exists": _record_exists,
        "can_access": _record_access,
        "validate_anchor": _validate_anchor,
        "title": title,
        "url": url,
    }
