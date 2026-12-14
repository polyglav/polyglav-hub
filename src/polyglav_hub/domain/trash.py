from __future__ import annotations

import json
import sqlite3
from typing import Any

from flask import current_app, has_app_context

from ..errors import ApiError
from .apps import require_app
from .clock import new_id, now_iso


def trash_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    try:
        payload = json.loads(row["payload_json"])
    except (TypeError, ValueError):
        payload = {}
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "title": row["title"],
        "deleted_by": row["deleted_by"],
        "deleted_at": row["deleted_at"],
        "payload": payload,
    }


def _handler(entity_type: str) -> dict[str, Any]:
    if not entity_type:
        raise ApiError("validation_error", "Trash entity type is required", 422, {"field": "entity_type"})
    if not has_app_context():
        raise ApiError("validation_error", "Trash handler is unavailable", 422, {"field": "entity_type"})
    registry = current_app.extensions.get("extensions")
    record = registry.get_active_contribution("trash_handlers", entity_type) if registry else None
    if record is None:
        raise ApiError(
            "validation_error",
            "Unknown or inactive trash handler",
            422,
            {"field": "entity_type"},
        )
    handler = record["value"]
    if not isinstance(handler, dict) or not callable(handler.get("restore")) or not callable(handler.get("purge")):
        raise ApiError("validation_error", "Trash handler is invalid", 422, {"field": "entity_type"})
    return handler


def get_entry(connection: sqlite3.Connection, entry_id: str) -> sqlite3.Row | None:
    return connection.execute("SELECT * FROM trash_entries WHERE id = ?", (entry_id,)).fetchone()


def add_trash_entry(
    connection: sqlite3.Connection,
    app_id: str,
    entity_type: str,
    entity_id: str,
    title: str,
    deleted_by: str | None = None,
    *,
    payload: Any = None,
) -> dict[str, Any]:
    require_app(connection, app_id)
    _handler(entity_type)
    if not entity_id or not title:
        raise ApiError("validation_error", "Trash entity id and title are required", 422)
    try:
        payload_json = json.dumps(payload or {}, sort_keys=True)
    except (TypeError, ValueError):
        raise ApiError("validation_error", "Trash payload must be JSON", 422) from None
    existing = connection.execute(
        "SELECT id FROM trash_entries WHERE app_id = ? AND entity_type = ? AND entity_id = ?",
        (app_id, entity_type, entity_id),
    ).fetchone()
    entry_id = existing["id"] if existing is not None else new_id()
    connection.execute(
        """
        INSERT INTO trash_entries
            (id, app_id, entity_type, entity_id, title, deleted_by, deleted_at, payload_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(app_id, entity_type, entity_id) DO UPDATE SET
            title = excluded.title,
            deleted_by = excluded.deleted_by,
            deleted_at = excluded.deleted_at,
            payload_json = excluded.payload_json
        """,
        (
            entry_id,
            app_id,
            entity_type,
            entity_id,
            title,
            deleted_by,
            now_iso(),
            payload_json,
        ),
    )
    row = connection.execute(
        "SELECT * FROM trash_entries WHERE app_id = ? AND entity_type = ? AND entity_id = ?",
        (app_id, entity_type, entity_id),
    ).fetchone()
    return trash_dict(row) or {}


def list_trash(
    connection: sqlite3.Connection,
    app_id: str,
    *,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    require_app(connection, app_id)
    rows = connection.execute(
        """
        SELECT * FROM trash_entries WHERE app_id = ?
        ORDER BY deleted_at DESC, rowid DESC LIMIT ? OFFSET ?
        """,
        (app_id, max(1, min(int(limit), 200)), max(0, int(offset))),
    ).fetchall()
    return [trash_dict(row) or {} for row in rows]


def _owned_row(connection: sqlite3.Connection, app_id: str, entry_id: str) -> sqlite3.Row:
    row = get_entry(connection, entry_id)
    if row is None or row["app_id"] != app_id:
        raise ApiError("not_found", "Trash entry not found", 404)
    return row


def restore_trash(connection: sqlite3.Connection, app_id: str, entry_id: str) -> dict[str, Any]:
    row = _owned_row(connection, app_id, entry_id)
    entry = trash_dict(row) or {}
    handler = _handler(entry["entity_type"])
    handler["restore"](connection, entry)
    connection.execute("DELETE FROM trash_entries WHERE id = ?", (entry_id,))
    return entry


def purge_trash(connection: sqlite3.Connection, app_id: str, entry_id: str) -> dict[str, Any]:
    row = _owned_row(connection, app_id, entry_id)
    entry = trash_dict(row) or {}
    handler = _handler(entry["entity_type"])
    handler["purge"](connection, entry)
    connection.execute("DELETE FROM trash_entries WHERE id = ?", (entry_id,))
    return entry
