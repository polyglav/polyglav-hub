from __future__ import annotations

import json
import sqlite3
from typing import Any

from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.domain.users import get_user_by_email
from polyglav_hub.errors import ApiError

from . import services

HOOK_KEY = "databases.data"


def _json_object(raw: Any) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _remap_value(value: Any, flat: dict[str, str]) -> Any:
    if isinstance(value, str):
        return flat.get(value, value)
    if isinstance(value, list):
        return [_remap_value(item, flat) for item in value]
    if isinstance(value, dict):
        return {key: _remap_value(item, flat) for key, item in value.items()}
    return value


def export_databases(connection: sqlite3.Connection, app_id: str) -> dict[str, Any]:
    database_rows = connection.execute(
        """
        SELECT databases.*, users.email AS creator_email
        FROM databases LEFT JOIN users ON users.id = databases.created_by
        WHERE databases.app_id = ? AND databases.deleted_at IS NULL
        ORDER BY databases.created_at ASC, databases.rowid ASC
        """,
        (app_id,),
    ).fetchall()
    databases = [
        {
            "id": row["id"],
            "title": row["title"],
            "icon": row["icon"],
            "description": row["description"],
            "created_by_email": row["creator_email"] or "",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        for row in database_rows
    ]
    database_ids = [item["id"] for item in databases]
    if not database_ids:
        return {
            "format": 1,
            "databases": [],
            "attributes": [],
            "views": [],
            "records": [],
            "relations": [],
            "page_references": [],
            "external_references": [],
        }
    placeholders = ",".join("?" for _ in database_ids)
    attrs = [
        {
            "id": row["id"],
            "database_id": row["database_id"],
            "key": row["key"],
            "name": row["name"],
            "type": row["type"],
            "config": _json_object(row["config_json"]),
            "position": int(row["position"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        for row in connection.execute(
            f"""
            SELECT * FROM database_attributes
            WHERE app_id = ? AND database_id IN ({placeholders})
            ORDER BY database_id, position, rowid
            """,
            (app_id, *database_ids),
        ).fetchall()
    ]
    views = [
        {
            "id": row["id"],
            "database_id": row["database_id"],
            "name": row["name"],
            "type": row["type"],
            "config": _json_object(row["config_json"]),
            "position": int(row["position"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        for row in connection.execute(
            f"""
            SELECT * FROM database_views
            WHERE app_id = ? AND database_id IN ({placeholders})
            ORDER BY database_id, position, rowid
            """,
            (app_id, *database_ids),
        ).fetchall()
    ]
    record_rows = connection.execute(
        f"""
        SELECT database_records.*, users.email AS creator_email
        FROM database_records LEFT JOIN users ON users.id = database_records.created_by
        WHERE database_records.app_id = ? AND database_records.deleted_at IS NULL
          AND database_records.database_id IN ({placeholders})
        ORDER BY database_records.created_at ASC, database_records.rowid ASC
        """,
        (app_id, *database_ids),
    ).fetchall()
    records = [
        {
            "id": row["id"],
            "database_id": row["database_id"],
            "title": row["title"],
            "values": _json_object(row["values_json"]),
            "created_by_email": row["creator_email"] or "",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
        for row in record_rows
    ]
    record_ids = [item["id"] for item in records]
    if not record_ids:
        return {
            "format": 1,
            "databases": databases,
            "attributes": attrs,
            "views": views,
            "records": [],
            "relations": [],
            "page_references": [],
            "external_references": [],
        }
    rec_placeholders = ",".join("?" for _ in record_ids)
    relations = [
        {
            "record_id": row["record_id"],
            "attribute_id": row["attribute_id"],
            "target_record_id": row["target_record_id"],
            "position": int(row["position"]),
        }
        for row in connection.execute(
            f"""
            SELECT * FROM database_relations
            WHERE app_id = ? AND record_id IN ({rec_placeholders})
            ORDER BY record_id, attribute_id, position, rowid
            """,
            (app_id, *record_ids),
        ).fetchall()
    ]
    page_references = [
        {
            "record_id": row["record_id"],
            "attribute_id": row["attribute_id"],
            "target_app_id": row["target_app_id"],
            "target_page_id": row["target_page_id"],
            "position": int(row["position"]),
        }
        for row in connection.execute(
            f"""
            SELECT * FROM database_page_references
            WHERE app_id = ? AND record_id IN ({rec_placeholders})
            ORDER BY record_id, attribute_id, position, rowid
            """,
            (app_id, *record_ids),
        ).fetchall()
    ]
    external = [
        {
            "database_id": next(
                (rec["database_id"] for rec in records if rec["id"] == ref["record_id"]),
                "",
            ),
            "record_id": ref["record_id"],
            "attribute_id": ref["attribute_id"],
            "target_app_id": ref["target_app_id"],
            "target_page_id": ref["target_page_id"],
        }
        for ref in page_references
    ]
    return {
        "format": 1,
        "databases": databases,
        "attributes": attrs,
        "views": views,
        "records": records,
        "relations": relations,
        "page_references": page_references,
        "external_references": external,
    }


def _list(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    raw = payload.get(key) or []
    if not isinstance(raw, list):
        raise ApiError("validation_error", f"Archive {key} section is invalid", 422)
    return [item for item in raw if isinstance(item, dict)]


def import_databases(
    connection: sqlite3.Connection,
    app_id: str,
    payload: Any,
    file_ids: dict[str, str],
) -> dict[str, dict[str, str]]:
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Archive databases payload is invalid", 422)
    app_row = connection.execute("SELECT owner_id FROM apps WHERE id = ?", (app_id,)).fetchone()
    if app_row is None:
        raise ApiError("not_found", "App not found", 404)
    owner_id = str(app_row["owner_id"])
    raw_databases = _list(payload, "databases")
    raw_attributes = _list(payload, "attributes")
    raw_views = _list(payload, "views")
    raw_records = _list(payload, "records")
    raw_relations = _list(payload, "relations")
    raw_pages = _list(payload, "page_references")
    db_map = {str(item.get("id") or ""): new_id() for item in raw_databases}
    attr_map = {str(item.get("id") or ""): new_id() for item in raw_attributes}
    view_map = {str(item.get("id") or ""): new_id() for item in raw_views}
    record_map = {str(item.get("id") or ""): new_id() for item in raw_records}
    if "" in db_map or "" in attr_map or "" in view_map or "" in record_map:
        raise ApiError("validation_error", "Archive database ids are missing", 422)
    if len(db_map) != len(raw_databases) or len(attr_map) != len(raw_attributes) or len(record_map) != len(raw_records):
        raise ApiError("validation_error", "Archive contains duplicate database ids", 422)
    flat: dict[str, str] = {}
    for mapping in (db_map, attr_map, view_map, record_map, file_ids):
        flat.update(mapping)
    now = now_iso()
    database_owner: dict[str, str] = {}
    for item in raw_databases:
        old_id = str(item["id"])
        new_id_value = db_map[old_id]
        database_owner[new_id_value] = old_id
        creator = get_user_by_email(connection, str(item.get("created_by_email") or ""))
        connection.execute(
            """
            INSERT INTO databases
                (id, app_id, title, icon, description, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id_value,
                app_id,
                str(item.get("title") or "Database")[:120],
                str(item.get("icon") or "database")[:40],
                str(item.get("description") or "")[:1000],
                creator["id"] if creator else owner_id,
                str(item.get("created_at") or now),
                str(item.get("updated_at") or now),
            ),
        )
    attr_clean: dict[str, dict[str, Any]] = {}
    for item in raw_attributes:
        old_id = str(item["id"])
        old_db = str(item.get("database_id") or "")
        if old_db not in db_map or old_id not in attr_map:
            raise ApiError("validation_error", "Archive attribute references a missing database", 422)
        attr_type = str(item.get("type") or "text")
        config = _remap_value(item.get("config") or {}, flat)
        clean_config = services._validate_attribute_config(
            connection, app_id, db_map[old_db], attr_type, config
        )
        key = str(item.get("key") or "")
        if not services._KEY_RE.fullmatch(key):
            raise ApiError("validation_error", "Archive attribute key is invalid", 422)
        name = str(item.get("name") or key)[:80]
        connection.execute(
            """
            INSERT INTO database_attributes
                (id, app_id, database_id, key, name, type, config_json, position, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attr_map[old_id],
                app_id,
                db_map[old_db],
                key,
                name,
                attr_type,
                json.dumps(clean_config, sort_keys=True),
                int(item.get("position") or 1),
                str(item.get("created_at") or now),
                str(item.get("updated_at") or now),
            ),
        )
        attr_clean[old_id] = {"type": attr_type, "config": clean_config, "key": key}
    for item in raw_views:
        old_id = str(item["id"])
        old_db = str(item.get("database_id") or "")
        if old_db not in db_map or old_id not in view_map:
            raise ApiError("validation_error", "Archive view references a missing database", 422)
        config = _remap_value(item.get("config") or {}, flat)
        attrs = services.list_attributes(connection, app_id, db_map[old_db])
        clean_config = services._validate_view_config(
            connection, app_id, db_map[old_db], str(item.get("type") or "table"), config, attrs
        )
        connection.execute(
            """
            INSERT INTO database_views
                (id, app_id, database_id, name, type, config_json, position, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                view_map[old_id],
                app_id,
                db_map[old_db],
                str(item.get("name") or "View")[:80],
                str(item.get("type") or "table"),
                json.dumps(clean_config, sort_keys=True),
                int(item.get("position") or 1),
                str(item.get("created_at") or now),
                str(item.get("updated_at") or now),
            ),
        )
    for item in raw_records:
        old_id = str(item["id"])
        old_db = str(item.get("database_id") or "")
        if old_db not in db_map or old_id not in record_map:
            raise ApiError("validation_error", "Archive record references a missing database", 422)
        creator = get_user_by_email(connection, str(item.get("created_by_email") or ""))
        scalar = item.get("values") if isinstance(item.get("values"), dict) else {}
        connection.execute(
            """
            INSERT INTO database_records
                (id, app_id, database_id, title, values_json, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_map[old_id],
                app_id,
                db_map[old_db],
                str(item.get("title") or "Untitled")[:200],
                json.dumps(scalar, sort_keys=True),
                creator["id"] if creator else owner_id,
                str(item.get("created_at") or now),
                str(item.get("updated_at") or now),
            ),
        )
    for item in raw_relations:
        old_record = str(item.get("record_id") or "")
        old_target = str(item.get("target_record_id") or "")
        old_attr = str(item.get("attribute_id") or "")
        if old_record not in record_map or old_target not in record_map or old_attr not in attr_map:
            raise ApiError("validation_error", "Archive relation is invalid", 422)
        record_row = connection.execute(
            "SELECT database_id FROM database_records WHERE id = ?", (record_map[old_record],)
        ).fetchone()
        connection.execute(
            """
            INSERT INTO database_relations
                (id, app_id, database_id, record_id, attribute_id, target_record_id, position)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(),
                app_id,
                record_row["database_id"],
                record_map[old_record],
                attr_map[old_attr],
                record_map[old_target],
                int(item.get("position") or 1),
            ),
        )
    for item in raw_pages:
        old_record = str(item.get("record_id") or "")
        old_attr = str(item.get("attribute_id") or "")
        target_app = str(item.get("target_app_id") or item.get("app_id") or "")
        target_page = str(item.get("target_page_id") or item.get("page_id") or "")
        if old_record not in record_map or old_attr not in attr_map or not target_app or not target_page:
            raise ApiError("validation_error", "Archive page reference is invalid", 422)
        record_row = connection.execute(
            "SELECT database_id FROM database_records WHERE id = ?", (record_map[old_record],)
        ).fetchone()
        connection.execute(
            """
            INSERT INTO database_page_references
                (id, app_id, database_id, record_id, attribute_id,
                 target_app_id, target_page_id, position)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(),
                app_id,
                record_row["database_id"],
                record_map[old_record],
                attr_map[old_attr],
                target_app,
                target_page,
                int(item.get("position") or 1),
            ),
        )
    return {
        "databases.database": db_map,
        "databases.record": record_map,
        "databases.attribute": attr_map,
        "databases.view": view_map,
        "databases": db_map,
        "records": record_map,
        "attributes": attr_map,
        "views": view_map,
    }


def export_handler() -> dict[str, Any]:
    return {"key": HOOK_KEY, "export": export_databases, "import_": import_databases}
