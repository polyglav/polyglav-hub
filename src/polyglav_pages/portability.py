from __future__ import annotations

import json
import sqlite3
from typing import Any

from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.domain.users import get_user_by_email
from polyglav_hub.errors import ApiError

from . import services as pages
from polyglav_blocks import services as blocks

HOOK_KEY = "pages.data"


def _json_object(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def export_pages(connection: sqlite3.Connection, app_id: str) -> dict[str, Any]:
    kinds = []
    for row in connection.execute(
        "SELECT * FROM page_kinds WHERE app_id = ? ORDER BY key ASC", (app_id,)
    ).fetchall():
        kinds.append(
            {
                "id": row["id"],
                "key": row["key"],
                "name": row["name"],
                "schema": _json_object(row["schema_json"]),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )
    page_rows = connection.execute(
        "SELECT * FROM pages WHERE app_id = ? AND deleted_at IS NULL ORDER BY created_at ASC, rowid ASC",
        (app_id,),
    ).fetchall()
    page_list = []
    for row in page_rows:
        creator = connection.execute(
            "SELECT email FROM users WHERE id = ?", (row["created_by"],)
        ).fetchone()
        page_list.append(
            {
                "id": row["id"],
                "parent_id": row["parent_id"],
                "title": row["title"],
                "icon": row["icon"],
                "kind": row["kind"],
                "metadata": _json_object(row["metadata_json"]),
                "position": int(row["position"]),
                "created_by_email": creator["email"] if creator else "",
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )
    block_rows = connection.execute(
        """
        SELECT blocks.*, users.email AS creator_email
        FROM blocks LEFT JOIN users ON users.id = blocks.created_by
        WHERE blocks.app_id = ? AND blocks.container_type = 'pages.page'
          AND blocks.deleted_at IS NULL
        ORDER BY blocks.created_at ASC, blocks.position ASC, blocks.rowid ASC
        """,
        (app_id,),
    ).fetchall()
    block_list = [
        {
            "id": row["id"],
            "page_id": row["container_id"],
            "type": row["type"],
            "text": row["text"],
            "properties": _json_object(row["properties_json"]),
            "position": int(row["position"]),
            "created_by_email": row["creator_email"] or "",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        for row in block_rows
    ]
    link_rows = connection.execute(
        """
        SELECT source_page_id, target_page_id, source_block_id
        FROM page_links WHERE app_id = ? ORDER BY source_page_id, target_page_id
        """,
        (app_id,),
    ).fetchall()
    links = [
        {
            "source_page_id": row["source_page_id"],
            "target_page_id": row["target_page_id"],
            "block_id": row["source_block_id"],
        }
        for row in link_rows
    ]
    return {
        "format": 1,
        "page_kinds": kinds,
        "pages": page_list,
        "blocks": block_list,
        "links": links,
    }


def _remap_properties(value: Any, flat: dict[str, str]) -> Any:
    if isinstance(value, str):
        return flat.get(value, value)
    if isinstance(value, list):
        return [_remap_properties(item, flat) for item in value]
    if isinstance(value, dict):
        return {key: _remap_properties(item, flat) for key, item in value.items()}
    return value


def _import_kinds(
    connection: sqlite3.Connection,
    app_id: str,
    payload: list[Any],
    owner_id: str,
) -> dict[str, str]:
    kind_map: dict[str, str] = {}
    for item in payload:
        if not isinstance(item, dict):
            raise ApiError("validation_error", "Archive page kind is invalid", 422)
        key = str(item.get("key") or "").strip()
        if not key:
            raise ApiError("validation_error", "Archive page kind key is missing", 422)
        existing = connection.execute(
            "SELECT * FROM page_kinds WHERE app_id = ? AND key = ?", (app_id, key)
        ).fetchone()
        schema = item.get("schema") if isinstance(item.get("schema"), dict) else {}
        if existing is None:
            kind = pages.create_kind(connection, app_id, key, item.get("name") or key, schema)
        else:
            kind = pages.update_kind(
                connection, app_id, key, name=item.get("name") or existing["name"], schema=schema
            )
        if key == "document" and not payload:
            pages.ensure_kind(connection, app_id, "document")
        if item.get("id"):
            kind_map[str(item["id"])] = kind["id"]
    if not connection.execute(
        "SELECT 1 FROM page_kinds WHERE app_id = ? AND key = 'document'", (app_id,)
    ).fetchone():
        pages.ensure_kind(connection, app_id, "document")
    return kind_map


def _ordered_pages(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = {str(item.get("id") or "") for item in items}
    if "" in ids or len(ids) != len(items):
        raise ApiError("validation_error", "Archive page ids are missing or duplicated", 422)
    remaining = list(items)
    ordered: list[dict[str, Any]] = []
    inserted: set[str] = set()
    while remaining:
        progressed = False
        for item in list(remaining):
            parent_id = item.get("parent_id")
            if parent_id and str(parent_id) not in ids:
                raise ApiError("validation_error", "Archive page parent is missing", 422)
            if not parent_id or str(parent_id) in inserted:
                ordered.append(item)
                inserted.add(str(item["id"]))
                remaining.remove(item)
                progressed = True
        if not progressed:
            raise ApiError("validation_error", "Archive page hierarchy contains a cycle", 422)
    return ordered


def import_pages(
    connection: sqlite3.Connection,
    app_id: str,
    payload: Any,
    file_ids: dict[str, str],
) -> dict[str, dict[str, str]]:
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Archive Pages payload is invalid", 422)
    app_row = connection.execute("SELECT owner_id FROM apps WHERE id = ?", (app_id,)).fetchone()
    if app_row is None:
        raise ApiError("not_found", "App not found", 404)
    owner_id = str(app_row["owner_id"])
    raw_kinds = payload.get("page_kinds") or []
    raw_pages = payload.get("pages") or []
    raw_blocks = payload.get("blocks") or []
    if not isinstance(raw_kinds, list) or not isinstance(raw_pages, list) or not isinstance(raw_blocks, list):
        raise ApiError("validation_error", "Archive Pages sections are invalid", 422)
    kind_map = _import_kinds(connection, app_id, raw_kinds, owner_id)
    page_items = []
    for item in raw_pages:
        if not isinstance(item, dict):
            raise ApiError("validation_error", "Archive page is invalid", 422)
        page_items.append(item)
    ordered = _ordered_pages(page_items)
    page_map = {str(item["id"]): new_id() for item in ordered}
    block_map = {str(item.get("id") or ""): new_id() for item in raw_blocks if isinstance(item, dict)}
    if "" in block_map or len(block_map) != len(raw_blocks) or any(not isinstance(item, dict) for item in raw_blocks):
        raise ApiError("validation_error", "Archive block ids are missing or duplicated", 422)
    flat: dict[str, str] = {**file_ids, **page_map, **block_map}
    for item in ordered:
        old_id = str(item["id"])
        new_id_value = page_map[old_id]
        parent = str(item["parent_id"]) if item.get("parent_id") else None
        creator = get_user_by_email(connection, str(item.get("created_by_email") or ""))
        kind_key = str(item.get("kind") or "document")
        if connection.execute(
            "SELECT 1 FROM page_kinds WHERE app_id = ? AND key = ?", (app_id, kind_key)
        ).fetchone() is None:
            pages.ensure_kind(connection, app_id, kind_key)
        kind_record = pages.ensure_kind(connection, app_id, kind_key)
        metadata = pages.validate_metadata(kind_record, item.get("metadata") or {})
        connection.execute(
            """
            INSERT INTO pages
                (id, app_id, parent_id, title, icon, kind, metadata_json, position,
                 created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id_value,
                app_id,
                page_map[parent] if parent else None,
                str(item.get("title") or "Untitled")[:200],
                str(item.get("icon") or "note")[:40],
                kind_key,
                json.dumps(metadata, sort_keys=True),
                int(item.get("position") or 1),
                creator["id"] if creator else owner_id,
                str(item.get("created_at") or now_iso()),
                str(item.get("updated_at") or now_iso()),
            ),
        )
    for item in raw_blocks:
        old_id = str(item["id"])
        old_page_id = str(item.get("page_id") or "")
        if old_page_id not in page_map:
            raise ApiError("validation_error", "Archive block references a missing page", 422)
        block_type = str(item.get("type") or "")
        properties = _remap_properties(item.get("properties") or {}, flat)
        if not isinstance(properties, dict):
            raise ApiError("validation_error", "Archive block properties are invalid", 422)
        properties = blocks.validate_properties(connection, app_id, block_type, properties)
        creator = get_user_by_email(connection, str(item.get("created_by_email") or ""))
        connection.execute(
            """
            INSERT INTO blocks
                (id, app_id, container_type, container_id, type, text,
                 properties_json, position, created_by, created_at, updated_at)
            VALUES (?, ?, 'pages.page', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                block_map[old_id],
                app_id,
                page_map[old_page_id],
                block_type,
                str(item.get("text") or ""),
                json.dumps(properties, sort_keys=True),
                int(item.get("position") or 1),
                creator["id"] if creator else owner_id,
                str(item.get("created_at") or now_iso()),
                str(item.get("updated_at") or now_iso()),
            ),
        )
    from .links import rebuild_all_page_links

    rebuild_all_page_links(connection, app_id)
    return {
        "pages.page": page_map,
        "pages.block": block_map,
        "pages.kind": kind_map,
        "blocks": block_map,
        "pages": page_map,
        "page_kinds": kind_map,
    }


def export_handler() -> dict[str, Any]:
    return {
        "key": HOOK_KEY,
        "export": export_pages,
        "import_": import_pages,
    }


def cleanup(connection: sqlite3.Connection, app_id: str) -> None:
    connection.execute("DELETE FROM page_links WHERE app_id = ?", (app_id,))
    connection.execute("DELETE FROM pages WHERE app_id = ?", (app_id,))
    connection.execute("DELETE FROM page_kinds WHERE app_id = ?", (app_id,))


def uninstall_handler() -> dict[str, Any]:
    return {"key": "pages.cleanup", "cleanup": cleanup}
