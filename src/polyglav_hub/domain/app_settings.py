from __future__ import annotations

import json
import sqlite3
from typing import Any

from ..errors import ApiError
from ..extensions.catalog import get_app_definition
from .apps import require_app
from .clock import now_iso


def declared_settings(connection: sqlite3.Connection, app_row: sqlite3.Row) -> dict[str, dict[str, Any]]:
    definition = get_app_definition(connection, str(app_row["definition_key"]))
    if definition is None:
        return {}
    settings = definition.get("settings") or {}
    return {
        str(key): dict(schema)
        for key, schema in settings.items()
        if isinstance(schema, dict)
    }


def _validate_value(key: str, value: Any, schema: dict[str, Any]) -> Any:
    expected = schema.get("type")
    if expected == "boolean" and not isinstance(value, bool):
        raise ApiError(
            "validation_error", f"{key} must be a boolean", 422, {"field": key}
        )
    if expected == "string" and not isinstance(value, str):
        raise ApiError(
            "validation_error", f"{key} must be a string", 422, {"field": key}
        )
    if expected == "number" and (
        isinstance(value, bool) or not isinstance(value, (int, float))
    ):
        raise ApiError(
            "validation_error", f"{key} must be a number", 422, {"field": key}
        )
    if expected == "integer" and (
        isinstance(value, bool) or not isinstance(value, int)
    ):
        raise ApiError(
            "validation_error", f"{key} must be an integer", 422, {"field": key}
        )
    return value


def get_app_settings(
    connection: sqlite3.Connection,
    app_id: str,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    app_row = require_app(connection, app_id)
    declared = declared_settings(connection, app_row)
    effective: dict[str, Any] = {
        key: schema["default"]
        for key, schema in declared.items()
        if "default" in schema
    }
    rows = connection.execute(
        "SELECT key, value FROM app_settings WHERE app_id = ? ORDER BY key",
        (app_id,),
    ).fetchall()
    for row in rows:
        if row["key"] not in declared:
            continue
        try:
            effective[row["key"]] = json.loads(row["value"])
        except (TypeError, ValueError):
            continue
    return effective, declared


def set_app_settings(
    connection: sqlite3.Connection,
    app_id: str,
    updates: Any,
    *,
    actor_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    app_row = require_app(connection, app_id)
    if not isinstance(updates, dict):
        raise ApiError(
            "validation_error", "Settings must be an object", 422, {"field": "settings"}
        )
    declared = declared_settings(connection, app_row)
    validated: dict[str, Any] = {}
    for raw_key, value in updates.items():
        key = str(raw_key)
        if key not in declared:
            raise ApiError(
                "validation_error",
                f"Unknown app setting: {key}",
                422,
                {"field": key},
            )
        validated[key] = _validate_value(key, value, declared[key])
    now = now_iso()
    for key, value in validated.items():
        connection.execute(
            """
            INSERT INTO app_settings (app_id, key, value, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(app_id, key) DO UPDATE SET
                value = excluded.value,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (app_id, key, json.dumps(value), actor_id, now),
        )
    return get_app_settings(connection, app_id)
