from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from polyglav_hub.domain.apps import require_app
from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.errors import ApiError

_KIND_KEY_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_FIELD_TYPES = {"string", "number", "boolean"}


def _json_object(raw: Any, field: str) -> dict[str, Any]:
    if raw in (None, ""):
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}
    return {}


def kind_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    schema = _json_object(row["schema_json"], "schema")
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "key": row["key"],
        "name": row["name"],
        "schema": schema,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def page_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "parent_id": row["parent_id"],
        "title": row["title"],
        "icon": row["icon"],
        "kind": row["kind"],
        "metadata": _json_object(row["metadata_json"], "metadata"),
        "position": int(row["position"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "deleted_at": row["deleted_at"],
    }


def _validate_schema(schema: Any) -> dict[str, Any]:
    if schema is None:
        return {}
    if not isinstance(schema, dict):
        raise ApiError("validation_error", "Kind schema must be an object", 422, {"field": "schema"})
    fields = schema.get("fields", [])
    if fields is None:
        fields = []
    if not isinstance(fields, list):
        raise ApiError("validation_error", "Schema fields must be a list", 422, {"field": "schema"})
    clean_fields = []
    seen: set[str] = set()
    for field in fields:
        if not isinstance(field, dict):
            raise ApiError("validation_error", "Schema fields must be objects", 422)
        key = str(field.get("key") or "").strip()
        if not _KIND_KEY_RE.fullmatch(key) or key in seen:
            raise ApiError("validation_error", "Invalid or duplicate schema field key", 422)
        field_type = str(field.get("type") or "string")
        if field_type not in _FIELD_TYPES:
            raise ApiError("validation_error", "Unsupported schema field type", 422)
        seen.add(key)
        clean_fields.append(
            {
                "key": key,
                "label": str(field.get("label") or key.title())[:80],
                "type": field_type,
                "required": bool(field.get("required", False)),
            }
        )
    required = schema.get("required", [])
    if not isinstance(required, list) or not all(isinstance(item, str) for item in required):
        raise ApiError("validation_error", "Schema required list is invalid", 422)
    return {"fields": clean_fields, "required": list(dict.fromkeys(required))}


def _kind_row(connection: sqlite3.Connection, app_id: str, key: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM page_kinds WHERE app_id = ? AND key = ?",
        (app_id, key),
    ).fetchone()


def ensure_kind(
    connection: sqlite3.Connection,
    app_id: str,
    key: str = "document",
    name: str | None = None,
) -> dict[str, Any]:
    require_app(connection, app_id)
    clean_key = str(key or "document").strip()
    if not _KIND_KEY_RE.fullmatch(clean_key):
        raise ApiError("validation_error", "Kind key is invalid", 422, {"field": "kind"})
    row = _kind_row(connection, app_id, clean_key)
    if row is not None:
        return kind_dict(row) or {}
    now = now_iso()
    kind_id = new_id()
    connection.execute(
        """
        INSERT INTO page_kinds (id, app_id, key, name, schema_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, '{"fields": [], "required": []}', ?, ?)
        """,
        (
            kind_id,
            app_id,
            clean_key,
            str(name or clean_key.replace("_", " ").title()),
            now,
            now,
        ),
    )
    return kind_dict(_kind_row(connection, app_id, clean_key)) or {}


def list_kinds(connection: sqlite3.Connection, app_id: str) -> list[dict[str, Any]]:
    require_app(connection, app_id)
    rows = connection.execute(
        "SELECT * FROM page_kinds WHERE app_id = ? ORDER BY key ASC",
        (app_id,),
    ).fetchall()
    return [kind_dict(row) or {} for row in rows]


def create_kind(
    connection: sqlite3.Connection,
    app_id: str,
    key: Any,
    name: Any,
    schema: Any = None,
) -> dict[str, Any]:
    require_app(connection, app_id)
    clean_key = str(key or "").strip()
    clean_name = str(name or "").strip()
    if not _KIND_KEY_RE.fullmatch(clean_key):
        raise ApiError("validation_error", "Kind key is invalid", 422, {"field": "key"})
    if not clean_name or len(clean_name) > 80:
        raise ApiError("validation_error", "Kind name is required", 422, {"field": "name"})
    clean_schema = _validate_schema(schema)
    if _kind_row(connection, app_id, clean_key) is not None:
        raise ApiError("conflict", "Page kind already exists", 409, {"field": "key"})
    now = now_iso()
    connection.execute(
        """
        INSERT INTO page_kinds (id, app_id, key, name, schema_json, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (new_id(), app_id, clean_key, clean_name, json.dumps(clean_schema, sort_keys=True), now, now),
    )
    return kind_dict(_kind_row(connection, app_id, clean_key)) or {}


def update_kind(
    connection: sqlite3.Connection,
    app_id: str,
    kind_key: str,
    *,
    name: Any = None,
    schema: Any = None,
) -> dict[str, Any]:
    row = _kind_row(connection, app_id, kind_key)
    if row is None:
        raise ApiError("not_found", "Page kind not found", 404)
    clean_name = row["name"] if name is None else str(name).strip()
    if not clean_name or len(clean_name) > 80:
        raise ApiError("validation_error", "Kind name is required", 422, {"field": "name"})
    clean_schema = (
        kind_dict(row)["schema"] if schema is None else _validate_schema(schema)
    )
    connection.execute(
        "UPDATE page_kinds SET name = ?, schema_json = ?, updated_at = ? WHERE id = ?",
        (clean_name, json.dumps(clean_schema, sort_keys=True), now_iso(), row["id"]),
    )
    return kind_dict(_kind_row(connection, app_id, kind_key)) or {}


def validate_metadata(kind: dict[str, Any], metadata: Any) -> dict[str, Any]:
    if metadata is None:
        data: dict[str, Any] = {}
    elif isinstance(metadata, dict):
        data = dict(metadata)
    else:
        raise ApiError("validation_error", "Page metadata must be an object", 422, {"field": "metadata"})
    schema = kind.get("schema") or {}
    fields = {field["key"]: field for field in schema.get("fields") or []}
    required = list(schema.get("required") or []) + [
        key for key, field in fields.items() if field.get("required")
    ]
    for key in dict.fromkeys(required):
        if key not in data or data[key] in (None, ""):
            raise ApiError(
                "validation_error",
                f"Missing page metadata: {key}",
                422,
                {"field": "metadata", "key": key},
            )
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        field = fields.get(key)
        if field is None:
            cleaned[key] = value
            continue
        expected = field.get("type")
        if expected == "string" and not isinstance(value, str):
            raise ApiError("validation_error", f"Metadata {key} must be a string", 422)
        if expected == "number" and (
            isinstance(value, bool) or not isinstance(value, (int, float))
        ):
            raise ApiError("validation_error", f"Metadata {key} must be a number", 422)
        if expected == "boolean" and not isinstance(value, bool):
            raise ApiError("validation_error", f"Metadata {key} must be a boolean", 422)
        cleaned[key] = value
    try:
        json.dumps(cleaned)
    except (TypeError, ValueError):
        raise ApiError("validation_error", "Page metadata must be JSON", 422) from None
    return cleaned


def get_page(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    *,
    include_deleted: bool = False,
) -> sqlite3.Row | None:
    query = "SELECT * FROM pages WHERE id = ? AND app_id = ?"
    if not include_deleted:
        query += " AND deleted_at IS NULL"
    return connection.execute(query, (page_id, app_id)).fetchone()


def require_page(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    *,
    include_deleted: bool = False,
) -> sqlite3.Row:
    row = get_page(connection, app_id, page_id, include_deleted=include_deleted)
    if row is None:
        raise ApiError("not_found", "Page not found", 404)
    return row


def list_pages(
    connection: sqlite3.Connection,
    app_id: str,
    *,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    require_app(connection, app_id)
    query = "SELECT * FROM pages WHERE app_id = ?"
    if not include_deleted:
        query += " AND deleted_at IS NULL"
    query += " ORDER BY position ASC, created_at ASC, rowid ASC"
    return [page_dict(row) or {} for row in connection.execute(query, (app_id,)).fetchall()]


def descendants(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    *,
    include_deleted: bool = False,
) -> list[str]:
    result: list[str] = []
    queue = [page_id]
    while queue:
        current = queue.pop(0)
        if current in result:
            continue
        result.append(current)
        rows = connection.execute(
            "SELECT id FROM pages WHERE app_id = ? AND parent_id = ?"
            + ("" if include_deleted else " AND deleted_at IS NULL"),
            (app_id, current),
        ).fetchall()
        queue.extend(str(row["id"]) for row in rows)
    return result


def _validate_parent(
    connection: sqlite3.Connection,
    app_id: str,
    parent_id: str | None,
    page_id: str | None = None,
) -> None:
    if not parent_id:
        return
    if parent_id == page_id:
        raise ApiError("conflict", "A page cannot be its own parent", 409, {"field": "parent_id"})
    parent = get_page(connection, app_id, parent_id)
    if parent is None:
        raise ApiError("not_found", "Parent page not found", 404, {"field": "parent_id"})
    cursor: sqlite3.Row | None = parent
    while cursor is not None and page_id:
        if cursor["id"] == page_id:
            raise ApiError("conflict", "Page move would create a cycle", 409, {"field": "parent_id"})
        cursor = get_page(connection, app_id, str(cursor["parent_id"])) if cursor["parent_id"] else None


def _next_position(
    connection: sqlite3.Connection,
    app_id: str,
    parent_id: str | None,
    *,
    exclude_id: str | None = None,
) -> int:
    query = """
        SELECT COALESCE(MAX(position), 0) FROM pages
        WHERE app_id = ? AND COALESCE(parent_id, '') = ? AND deleted_at IS NULL
    """
    params: list[Any] = [app_id, parent_id or ""]
    if exclude_id:
        query += " AND id != ?"
        params.append(exclude_id)
    return int(connection.execute(query, params).fetchone()[0]) + 1


def create_page(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    title: Any,
    *,
    parent_id: str | None = None,
    kind: Any = "document",
    metadata: Any = None,
    icon: Any = "note",
) -> dict[str, Any]:
    require_app(connection, app_id)
    clean_title = str(title or "").strip()
    if not clean_title or len(clean_title) > 200:
        raise ApiError("validation_error", "Page title must be 1 to 200 characters", 422, {"field": "title"})
    _validate_parent(connection, app_id, parent_id)
    kind_record = ensure_kind(connection, app_id, str(kind or "document"))
    clean_meta = validate_metadata(kind_record, metadata)
    page_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO pages
            (id, app_id, parent_id, title, icon, kind, metadata_json, position,
             created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            page_id,
            app_id,
            parent_id,
            clean_title,
            str(icon or "note")[:40],
            kind_record["key"],
            json.dumps(clean_meta, sort_keys=True),
            _next_position(connection, app_id, parent_id),
            user_id,
            now,
            now,
        ),
    )
    from .indexing import index_page

    index_page(connection, app_id, page_id)
    return page_dict(require_page(connection, app_id, page_id)) or {}


def update_page(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    *,
    title: Any = None,
    icon: Any = None,
    kind: Any = None,
    metadata: Any = None,
    parent_id: Any = ...
) -> dict[str, Any]:
    row = require_page(connection, app_id, page_id)
    clean_title = row["title"] if title is None else str(title).strip()
    if not clean_title or len(clean_title) > 200:
        raise ApiError("validation_error", "Page title must be 1 to 200 characters", 422, {"field": "title"})
    clean_kind_key = str(row["kind"]) if kind is None else str(kind).strip()
    kind_record = ensure_kind(connection, app_id, clean_kind_key)
    if metadata is None:
        clean_meta = page_dict(row)["metadata"]
        if clean_kind_key != row["kind"]:
            clean_meta = validate_metadata(kind_record, clean_meta)
    else:
        clean_meta = validate_metadata(kind_record, metadata)
    new_parent = row["parent_id"]
    if parent_id is not ...:
        new_parent = str(parent_id) if parent_id else None
        _validate_parent(connection, app_id, new_parent, page_id)
    connection.execute(
        """
        UPDATE pages SET title = ?, icon = ?, kind = ?, metadata_json = ?,
                         parent_id = ?, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (
            clean_title,
            str(icon or row["icon"])[:40],
            clean_kind_key,
            json.dumps(clean_meta, sort_keys=True),
            new_parent,
            now_iso(),
            page_id,
            app_id,
        ),
    )
    from .indexing import index_page

    index_page(connection, app_id, page_id)
    return page_dict(require_page(connection, app_id, page_id)) or {}


def move_page(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    parent_id: str | None,
    position: int | None = None,
) -> dict[str, Any]:
    require_page(connection, app_id, page_id)
    _validate_parent(connection, app_id, parent_id, page_id)
    if position is None:
        clean_position = _next_position(connection, app_id, parent_id, exclude_id=page_id)
    else:
        clean_position = max(1, int(position))
    connection.execute(
        "UPDATE pages SET parent_id = ?, position = ?, updated_at = ? WHERE id = ? AND app_id = ?",
        (parent_id, clean_position, now_iso(), page_id, app_id),
    )
    return page_dict(require_page(connection, app_id, page_id)) or {}


def reorder_pages(
    connection: sqlite3.Connection,
    app_id: str,
    parent_id: str | None,
    page_ids: Any,
) -> list[dict[str, Any]]:
    require_app(connection, app_id)
    if not isinstance(page_ids, list) or not all(isinstance(item, str) for item in page_ids):
        raise ApiError("validation_error", "page_ids must be a list of ids", 422)
    rows = connection.execute(
        """
        SELECT id FROM pages WHERE app_id = ? AND COALESCE(parent_id, '') = ?
          AND deleted_at IS NULL
        """,
        (app_id, parent_id or ""),
    ).fetchall()
    existing = {str(row["id"]) for row in rows}
    if len(page_ids) != len(set(page_ids)) or set(page_ids) != existing:
        raise ApiError("validation_error", "page_ids must list every sibling page", 422)
    now = now_iso()
    for index, page_id in enumerate(page_ids, start=1):
        connection.execute(
            "UPDATE pages SET position = ?, updated_at = ? WHERE id = ? AND app_id = ?",
            (index, now, page_id, app_id),
        )
    return list_pages(connection, app_id)
