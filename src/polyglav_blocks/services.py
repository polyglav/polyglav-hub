from __future__ import annotations

import json
import sqlite3
from typing import Any

from flask import current_app, has_app_context

from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.domain.apps import get_membership, require_app
from polyglav_hub.errors import ApiError

BUILTIN_TYPES = (
    "heading",
    "paragraph",
    "bulleted_list_item",
    "numbered_list_item",
    "task",
    "quote",
    "code",
    "callout",
    "divider",
    "file",
    "image",
)

LABELS = {
    "heading": "Heading",
    "paragraph": "Paragraph",
    "bulleted_list_item": "Bulleted list",
    "numbered_list_item": "Numbered list",
    "task": "Todo",
    "quote": "Quote",
    "code": "Code",
    "callout": "Callout",
    "divider": "Divider",
    "file": "File",
    "image": "Image",
    "page_link": "Page link",
}


def _registry():
    if not has_app_context():
        raise ApiError("validation_error", "Blocks registry is unavailable", 422)
    registry = current_app.extensions.get("extensions")
    if registry is None:
        raise ApiError("validation_error", "Blocks registry is unavailable", 422)
    return registry


def block_types() -> list[dict[str, Any]]:
    registry = _registry()
    result = []
    for item in sorted(
        registry.active_contributions("block_types"),
        key=lambda entry: int(entry["value"].get("position", 999)),
    ):
        value = item["value"]
        result.append(
            {
                "key": str(value.get("key") or item["key"]),
                "label": str(value.get("label") or item["key"]),
                "position": int(value.get("position", 999)),
                "builtin": bool(value.get("builtin", False)),
            }
        )
    return result


def _type_definition(block_type: str) -> dict[str, Any]:
    if not block_type:
        raise ApiError("validation_error", "Block type is required", 422, {"field": "type"})
    record = _registry().get_active_contribution("block_types", block_type)
    if record is None or not isinstance(record["value"], dict):
        raise ApiError(
            "validation_error",
            "Unknown or inactive block type",
            422,
            {"field": "type"},
        )
    return record["value"]


def _container(container_type: str) -> dict[str, Any]:
    if not container_type:
        raise ApiError(
            "validation_error", "Container type is required", 422, {"field": "container_type"}
        )
    record = _registry().get_active_contribution("block_containers", container_type)
    if record is None or not isinstance(record["value"], dict):
        raise ApiError(
            "validation_error",
            "Unknown or inactive block container",
            422,
            {"field": "container_type"},
        )
    handler = record["value"]
    for hook in ("exists", "can_access", "on_blocks_changed"):
        if not callable(handler.get(hook)):
            raise ApiError("validation_error", "Block container handler is invalid", 422)
    return handler


def _check_container(
    connection: sqlite3.Connection,
    app_id: str,
    container_type: str,
    container_id: str,
    actor_id: str | None,
) -> dict[str, Any]:
    require_app(connection, app_id)
    handler = _container(container_type)
    if not str(container_id or "").strip():
        raise ApiError(
            "validation_error", "Container id is required", 422, {"field": "container_id"}
        )
    if not handler["exists"](connection, app_id, container_id):
        raise ApiError("not_found", "Block container not found", 404)
    if actor_id:
        try:
            allowed = bool(handler["can_access"](connection, app_id, container_id, actor_id))
        except Exception:  # noqa: BLE001 - handler failure denies access
            allowed = False
        if not allowed:
            raise ApiError("forbidden", "You cannot access this block container", 403)
    return handler


def block_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    try:
        properties = json.loads(row["properties_json"])
    except (TypeError, ValueError):
        properties = {}
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "container_type": row["container_type"],
        "container_id": row["container_id"],
        "type": row["type"],
        "text": row["text"],
        "properties": properties,
        "position": int(row["position"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "deleted_at": row["deleted_at"],
    }


def _row(connection: sqlite3.Connection, app_id: str, block_id: str) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM blocks WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (block_id, app_id),
    ).fetchone()
    if row is None:
        raise ApiError("not_found", "Block not found", 404)
    return row


def _validate_file(connection: sqlite3.Connection, app_id: str, file_id: str) -> str:
    if not file_id:
        raise ApiError("validation_error", "File block requires file_id", 422, {"field": "file_id"})
    row = connection.execute(
        "SELECT id FROM files WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (file_id, app_id),
    ).fetchone()
    if row is None:
        raise ApiError("validation_error", "Referenced file not found", 422, {"field": "file_id"})
    return file_id


def validate_properties(
    connection: sqlite3.Connection,
    app_id: str,
    block_type: str,
    properties: Any,
) -> dict[str, Any]:
    definition = _type_definition(block_type)
    if properties is None:
        props: dict[str, Any] = {}
    elif isinstance(properties, dict):
        props = dict(properties)
    else:
        raise ApiError(
            "validation_error", "Block properties must be an object", 422, {"field": "properties"}
        )
    if block_type == "heading":
        level = props.get("level", 1)
        if isinstance(level, bool) or not isinstance(level, int) or level not in {1, 2, 3}:
            raise ApiError("validation_error", "Heading level must be 1, 2, or 3", 422)
        props["level"] = level
    elif block_type == "task":
        props["checked"] = bool(props.get("checked", False))
    elif block_type == "code":
        props["language"] = str(props.get("language") or "")[:40]
    elif block_type in {"file", "image"}:
        props["file_id"] = _validate_file(connection, app_id, str(props.get("file_id") or ""))
    validator = definition.get("validate")
    if callable(validator):
        try:
            validated = validator(connection, app_id, props)
        except ApiError:
            raise
        except Exception as error:  # noqa: BLE001 - validation errors are user-facing
            raise ApiError("validation_error", str(error), 422) from None
        if validated is not None:
            if not isinstance(validated, dict):
                raise ApiError("validation_error", "Block validation must return an object", 422)
            props = validated
    try:
        json.dumps(props)
    except (TypeError, ValueError):
        raise ApiError("validation_error", "Block properties must be JSON", 422) from None
    return props


def list_blocks(
    connection: sqlite3.Connection,
    app_id: str,
    container_type: str,
    container_id: str,
    *,
    actor_id: str | None = None,
) -> list[dict[str, Any]]:
    _check_container(connection, app_id, container_type, container_id, actor_id)
    rows = connection.execute(
        """
        SELECT * FROM blocks
        WHERE app_id = ? AND container_type = ? AND container_id = ?
          AND deleted_at IS NULL
        ORDER BY position ASC, rowid ASC
        """,
        (app_id, container_type, container_id),
    ).fetchall()
    return [block_dict(row) or {} for row in rows]


def get_block(connection: sqlite3.Connection, app_id: str, block_id: str) -> dict[str, Any]:
    row = _row(connection, app_id, block_id)
    _check_container(
        connection, app_id, row["container_type"], row["container_id"], None
    )
    return block_dict(row) or {}


def create_block(
    connection: sqlite3.Connection,
    app_id: str,
    container_type: str,
    container_id: str,
    user_id: str,
    block_type: Any,
    text: Any = "",
    *,
    properties: Any = None,
    position: int | None = None,
) -> dict[str, Any]:
    handler = _check_container(connection, app_id, container_type, container_id, user_id)
    clean_type = str(block_type or "").strip()
    _type_definition(clean_type)
    clean_text = str(text or "")
    if len(clean_text) > 20000:
        raise ApiError("validation_error", "Block text is too long", 422)
    props = validate_properties(connection, app_id, clean_type, properties)
    if position is None:
        next_position = int(
            connection.execute(
                """
                SELECT COALESCE(MAX(position), 0) FROM blocks
                WHERE app_id = ? AND container_type = ? AND container_id = ?
                  AND deleted_at IS NULL
                """,
                (app_id, container_type, container_id),
            ).fetchone()[0]
        ) + 1
    else:
        next_position = max(1, int(position))
    block_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO blocks
            (id, app_id, container_type, container_id, type, text, properties_json,
             position, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            block_id,
            app_id,
            container_type,
            container_id,
            clean_type,
            clean_text,
            json.dumps(props, sort_keys=True),
            next_position,
            user_id,
            now,
            now,
        ),
    )
    handler["on_blocks_changed"](connection, app_id, container_id)
    return block_dict(_row(connection, app_id, block_id)) or {}


def update_block(
    connection: sqlite3.Connection,
    app_id: str,
    block_id: str,
    *,
    block_type: Any = None,
    text: Any = None,
    properties: Any = None,
) -> dict[str, Any]:
    row = _row(connection, app_id, block_id)
    handler = _check_container(
        connection, app_id, row["container_type"], row["container_id"], None
    )
    new_type = str(block_type or row["type"]).strip()
    _type_definition(new_type)
    clean_text = row["text"] if text is None else str(text)
    if len(clean_text) > 20000:
        raise ApiError("validation_error", "Block text is too long", 422)
    if properties is None:
        try:
            current_props = json.loads(row["properties_json"])
        except (TypeError, ValueError):
            current_props = {}
        props = validate_properties(connection, app_id, new_type, current_props)
    else:
        props = validate_properties(connection, app_id, new_type, properties)
    connection.execute(
        """
        UPDATE blocks SET type = ?, text = ?, properties_json = ?, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (
            new_type,
            clean_text,
            json.dumps(props, sort_keys=True),
            now_iso(),
            block_id,
            app_id,
        ),
    )
    handler["on_blocks_changed"](connection, app_id, row["container_id"])
    return block_dict(_row(connection, app_id, block_id)) or {}


def delete_block(
    connection: sqlite3.Connection,
    app_id: str,
    block_id: str,
    actor_id: str,
) -> None:
    row = _row(connection, app_id, block_id)
    handler = _check_container(
        connection, app_id, row["container_type"], row["container_id"], actor_id
    )
    now = now_iso()
    connection.execute(
        """
        UPDATE blocks SET deleted_at = ?, deleted_by = ?, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (now, actor_id, now, block_id, app_id),
    )
    handler["on_blocks_changed"](connection, app_id, row["container_id"])


def reorder_blocks(
    connection: sqlite3.Connection,
    app_id: str,
    container_type: str,
    container_id: str,
    block_ids: Any,
    actor_id: str,
) -> list[dict[str, Any]]:
    handler = _check_container(
        connection, app_id, container_type, container_id, actor_id
    )
    if not isinstance(block_ids, list) or not all(isinstance(item, str) for item in block_ids):
        raise ApiError(
            "validation_error", "block_ids must be a list of ids", 422, {"field": "block_ids"}
        )
    rows = connection.execute(
        """
        SELECT id FROM blocks
        WHERE app_id = ? AND container_type = ? AND container_id = ?
          AND deleted_at IS NULL
        """,
        (app_id, container_type, container_id),
    ).fetchall()
    existing = {str(row["id"]) for row in rows}
    if len(block_ids) != len(set(block_ids)) or set(block_ids) != existing:
        raise ApiError(
            "validation_error",
            "block_ids must list every active block exactly once",
            422,
            {"field": "block_ids"},
        )
    now = now_iso()
    for index, block_id in enumerate(block_ids, start=1):
        connection.execute(
            "UPDATE blocks SET position = ?, updated_at = ? WHERE id = ? AND app_id = ?",
            (index, now, block_id, app_id),
        )
    handler["on_blocks_changed"](connection, app_id, container_id)
    return list_blocks(
        connection, app_id, container_type, container_id, actor_id=None
    )


def set_task_state(
    connection: sqlite3.Connection,
    app_id: str,
    block_id: str,
    checked: bool,
) -> dict[str, Any]:
    row = _row(connection, app_id, block_id)
    if row["type"] != "task":
        raise ApiError("validation_error", "Only task blocks have a checked state", 422)
    try:
        properties = json.loads(row["properties_json"])
    except (TypeError, ValueError):
        properties = {}
    properties["checked"] = bool(checked)
    return update_block(connection, app_id, block_id, properties=properties)
