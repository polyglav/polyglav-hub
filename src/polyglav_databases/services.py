from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import date
from typing import Any

from polyglav_hub.domain.apps import require_app
from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.errors import ApiError

from . import references

ATTRIBUTE_TYPES = (
    "text",
    "number",
    "checkbox",
    "date",
    "datetime",
    "date_range",
    "datetime_range",
    "select",
    "multi_select",
    "relation",
    "page_reference",
    "rollup",
)
VIEW_TYPES = ("table", "board", "calendar", "gallery", "list")
OPEN_MODES = ("side", "center", "full")
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _json_object(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _clean_text(value: Any, field: str, *, max_length: int, required: bool = False) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ApiError("validation_error", f"{field} is required", 422, {"field": field})
    if len(text) > max_length:
        raise ApiError(
            "validation_error",
            f"{field} must be at most {max_length} characters",
            422,
            {"field": field},
        )
    return text


def _clean_date(value: Any, field: str = "date") -> str | None:
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip()
    if not _DATE_RE.fullmatch(text):
        raise ApiError("validation_error", f"{field} must be YYYY-MM-DD", 422, {"field": field})
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise ApiError(
            "validation_error", f"{field} must be a valid date", 422, {"field": field}
        ) from None
    if parsed.isoformat() != text:
        raise ApiError("validation_error", f"{field} must be YYYY-MM-DD", 422, {"field": field})
    return text


def _clean_number(value: Any) -> int | float | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError("validation_error", "Value must be a number", 422, {"field": "values"})
    if isinstance(value, float) and not math.isfinite(value):
        raise ApiError("validation_error", "Value must be finite", 422, {"field": "values"})
    return value


# ---- databases -----------------------------------------------------------


def database_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = {
        "id": row["id"],
        "app_id": row["app_id"],
        "title": row["title"],
        "icon": row["icon"],
        "description": row["description"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "deleted_at": row["deleted_at"],
        "schema_locked": bool(row["schema_locked"]) if "schema_locked" in row.keys() else False,
    }
    keys = row.keys()
    for count_key in ("record_count", "attribute_count", "view_count"):
        if count_key in keys:
            data[count_key] = int(row[count_key] or 0)
    return data


def get_database(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    *,
    include_deleted: bool = False,
) -> sqlite3.Row | None:
    query = "SELECT * FROM databases WHERE id = ? AND app_id = ?"
    if not include_deleted:
        query += " AND deleted_at IS NULL"
    return connection.execute(query, (database_id, app_id)).fetchone()


def require_database(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    *,
    include_deleted: bool = False,
) -> sqlite3.Row:
    row = get_database(connection, app_id, database_id, include_deleted=include_deleted)
    if row is None:
        raise ApiError("not_found", "Database not found", 404)
    return row


def list_databases(connection: sqlite3.Connection, app_id: str) -> list[dict[str, Any]]:
    require_app(connection, app_id)
    rows = connection.execute(
        """
        SELECT databases.*,
               (SELECT COUNT(*) FROM database_records r
                WHERE r.app_id = databases.app_id AND r.database_id = databases.id
                  AND r.deleted_at IS NULL) AS record_count,
               (SELECT COUNT(*) FROM database_attributes a
                WHERE a.app_id = databases.app_id AND a.database_id = databases.id)
                   AS attribute_count,
               (SELECT COUNT(*) FROM database_views v
                WHERE v.app_id = databases.app_id AND v.database_id = databases.id)
                   AS view_count
        FROM databases
        WHERE databases.app_id = ? AND databases.deleted_at IS NULL
        ORDER BY databases.created_at ASC, databases.rowid ASC
        """,
        (app_id,),
    ).fetchall()
    return [database_dict(row) or {} for row in rows]


def database_detail(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
) -> dict[str, Any]:
    row = require_database(connection, app_id, database_id)
    database = database_dict(row) or {}
    database["record_count"] = int(
        connection.execute(
            "SELECT COUNT(*) FROM database_records WHERE app_id = ? AND database_id = ? AND deleted_at IS NULL",
            (app_id, database_id),
        ).fetchone()[0]
    )
    return {
        "database": database,
        "attributes": list_attributes(connection, app_id, database_id),
        "views": list_views(connection, app_id, database_id),
    }


def create_database(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    title: Any,
    *,
    icon: Any = "database",
    description: Any = "",
    schema_locked: bool = False,
) -> dict[str, Any]:
    require_app(connection, app_id)
    clean_title = _clean_text(title, "title", max_length=120, required=True)
    clean_icon = _clean_text(icon or "database", "icon", max_length=40) or "database"
    clean_description = _clean_text(description, "description", max_length=1000)
    database_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO databases
            (id, app_id, title, icon, description, schema_locked, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            database_id, app_id, clean_title, clean_icon, clean_description,
            1 if schema_locked else 0, actor_id, now, now,
        ),
    )
    connection.execute(
        """
        INSERT INTO database_views
            (id, app_id, database_id, name, type, config_json, position, created_at, updated_at)
        VALUES (?, ?, ?, ?, 'table', ?, 1, ?, ?)
        """,
        (
            new_id(),
            app_id,
            database_id,
            "Table",
            json.dumps(
                {
                    "fields": [],
                    "filters": [],
                    "sorts": [],
                    "open_mode": "side",
                    "group_by": None,
                    "date_field": None,
                    "gallery_fields": [],
                },
                sort_keys=True,
            ),
            now,
            now,
        ),
    )
    from .indexing import index_database

    index_database(connection, app_id, database_id)
    return database_dict(require_database(connection, app_id, database_id)) or {}


def update_database(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    *,
    title: Any = None,
    icon: Any = None,
    description: Any = None,
) -> dict[str, Any]:
    row = require_database(connection, app_id, database_id)
    clean_title = (
        str(row["title"])
        if title is None
        else _clean_text(title, "title", max_length=120, required=True)
    )
    clean_icon = (
        str(row["icon"])
        if icon is None
        else (_clean_text(icon or "database", "icon", max_length=40) or "database")
    )
    clean_description = (
        str(row["description"])
        if description is None
        else _clean_text(description, "description", max_length=1000)
    )
    connection.execute(
        """
        UPDATE databases SET title = ?, icon = ?, description = ?, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (clean_title, clean_icon, clean_description, now_iso(), database_id, app_id),
    )
    from .indexing import index_database

    index_database(connection, app_id, database_id)
    return database_dict(require_database(connection, app_id, database_id)) or {}


# ---- attributes ----------------------------------------------------------


def attribute_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "database_id": row["database_id"],
        "key": row["key"],
        "name": row["name"],
        "type": row["type"],
        "config": _json_object(row["config_json"]),
        "position": int(row["position"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_attributes(
    connection: sqlite3.Connection, app_id: str, database_id: str
) -> list[dict[str, Any]]:
    require_database(connection, app_id, database_id)
    rows = connection.execute(
        """
        SELECT * FROM database_attributes
        WHERE app_id = ? AND database_id = ?
        ORDER BY position ASC, created_at ASC, rowid ASC
        """,
        (app_id, database_id),
    ).fetchall()
    return [attribute_dict(row) or {} for row in rows]


def get_attribute(
    connection: sqlite3.Connection, app_id: str, database_id: str, attribute_id: str
) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT * FROM database_attributes
        WHERE id = ? AND app_id = ? AND database_id = ?
        """,
        (attribute_id, app_id, database_id),
    ).fetchone()


def require_attribute(
    connection: sqlite3.Connection, app_id: str, database_id: str, attribute_id: str
) -> sqlite3.Row:
    row = get_attribute(connection, app_id, database_id, attribute_id)
    if row is None:
        raise ApiError("not_found", "Field not found", 404)
    return row


def _validate_attribute_config(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    attribute_type: str,
    config: Any,
) -> dict[str, Any]:
    if attribute_type not in ATTRIBUTE_TYPES:
        raise ApiError("validation_error", "Unsupported field type", 422, {"field": "type"})
    raw = config if isinstance(config, dict) else {}
    if config is not None and not isinstance(config, dict):
        raise ApiError("validation_error", "Field configuration must be an object", 422, {"field": "config"})
    if attribute_type in {"select", "multi_select"}:
        options = raw.get("options", [])
        if options is None:
            options = []
        if not isinstance(options, list):
            raise ApiError("validation_error", "Options must be a list", 422, {"field": "options"})
        cleaned: list[str] = []
        for option in options:
            text = str(option or "").strip()
            if not text or len(text) > 80:
                raise ApiError(
                    "validation_error", "Options must be 1 to 80 characters", 422, {"field": "options"}
                )
            if text not in cleaned:
                cleaned.append(text)
        if len(cleaned) > 100:
            raise ApiError("validation_error", "Too many options", 422, {"field": "options"})
        return {"options": cleaned}
    if attribute_type == "relation":
        target_id = str(raw.get("database_id") or raw.get("target_database_id") or "").strip()
        if not target_id:
            raise ApiError(
                "validation_error", "Relation requires a target database", 422, {"field": "database_id"}
            )
        if get_database(connection, app_id, target_id) is None:
            raise ApiError("validation_error", "Relation target database not found", 422, {"field": "database_id"})
        return {"database_id": target_id, "multiple": bool(raw.get("multiple", False))}
    if attribute_type == "page_reference":
        return {"multiple": bool(raw.get("multiple", False))}
    if attribute_type == "rollup":
        relation_field = str(raw.get("relation_field") or "").strip()
        aggregation = str(raw.get("aggregation") or "count")
        if not relation_field:
            raise ApiError(
                "validation_error", "Rollup requires a relation field", 422, {"field": "relation_field"}
            )
        if aggregation not in {"count", "finished_percent"}:
            raise ApiError("validation_error", "Unsupported rollup aggregation", 422)
        return {
            "relation_field": relation_field,
            "target_field": str(raw.get("target_field") or "").strip(),
            "aggregation": aggregation,
        }
    return {}


def _derive_key(connection: sqlite3.Connection, app_id: str, database_id: str, name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")
    if not base or not base[0].isalpha():
        base = f"field_{base}" if base else "field"
    base = base[:48]
    candidate = base
    suffix = 2
    while connection.execute(
        "SELECT 1 FROM database_attributes WHERE app_id = ? AND database_id = ? AND key = ?",
        (app_id, database_id, candidate),
    ).fetchone():
        candidate = f"{base[:54]}_{suffix}"
        suffix += 1
    return candidate


def _require_schema_editable(
    connection: sqlite3.Connection, app_id: str, database_id: str
) -> sqlite3.Row:
    row = require_database(connection, app_id, database_id)
    if bool(row["schema_locked"]):
        raise ApiError("conflict", "Database schema is managed and cannot be changed", 409)
    return row


def create_attribute(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    name: Any,
    attribute_type: Any,
    *,
    key: Any = None,
    config: Any = None,
    position: int | None = None,
) -> dict[str, Any]:
    _require_schema_editable(connection, app_id, database_id)
    clean_name = _clean_text(name, "name", max_length=80, required=True)
    clean_type = str(attribute_type or "").strip()
    clean_config = _validate_attribute_config(
        connection, app_id, database_id, clean_type, config
    )
    if key is None or str(key).strip() == "":
        clean_key = _derive_key(connection, app_id, database_id, clean_name)
    else:
        clean_key = str(key).strip()
        if not _KEY_RE.fullmatch(clean_key):
            raise ApiError("validation_error", "Invalid field key", 422, {"field": "key"})
        if connection.execute(
            "SELECT 1 FROM database_attributes WHERE app_id = ? AND database_id = ? AND key = ?",
            (app_id, database_id, clean_key),
        ).fetchone():
            raise ApiError("conflict", "Field key already exists", 409, {"field": "key"})
    if position is None:
        position = int(
            connection.execute(
                "SELECT COALESCE(MAX(position), 0) FROM database_attributes WHERE app_id = ? AND database_id = ?",
                (app_id, database_id),
            ).fetchone()[0]
        ) + 1
    attribute_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO database_attributes
            (id, app_id, database_id, key, name, type, config_json, position, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            attribute_id,
            app_id,
            database_id,
            clean_key,
            clean_name,
            clean_type,
            json.dumps(clean_config, sort_keys=True),
            max(1, int(position)),
            now,
            now,
        ),
    )
    return attribute_dict(require_attribute(connection, app_id, database_id, attribute_id)) or {}


def _validate_range_datetime(value: Any, field: str) -> str:
    from datetime import datetime

    try:
        parsed = datetime.fromisoformat(str(value or ""))
    except ValueError:
        raise ApiError("validation_error", f"{field} must be ISO datetime", 422) from None
    if parsed.tzinfo is None:
        raise ApiError("validation_error", f"{field} requires a timezone", 422)
    return parsed.isoformat()


def _validate_scalar_value(attribute: dict[str, Any], value: Any) -> Any:
    attr_type = attribute["type"]
    if attr_type == "text":
        if value is None or value == "":
            return None
        if not isinstance(value, str):
            raise ApiError("validation_error", f"Field {attribute['name']} must be text", 422)
        if len(value) > 4000:
            raise ApiError("validation_error", f"Field {attribute['name']} is too long", 422)
        return value
    if attr_type == "number":
        return _clean_number(value)
    if attr_type == "checkbox":
        if value is None:
            return None
        if not isinstance(value, bool):
            raise ApiError("validation_error", f"Field {attribute['name']} must be a checkbox", 422)
        return value
    if attr_type == "date":
        return _clean_date(value, f"Field {attribute['name']}")
    if attr_type == "datetime":
        if value is None or value == "":
            return None
        from datetime import datetime

        try:
            parsed = datetime.fromisoformat(str(value))
        except ValueError:
            raise ApiError(
                "validation_error", f"Field {attribute['name']} must be ISO datetime", 422
            ) from None
        if parsed.tzinfo is None:
            raise ApiError(
                "validation_error", f"Field {attribute['name']} requires a timezone", 422
            )
        return parsed.isoformat()
    if attr_type in {"date_range", "datetime_range"}:
        if value is None or value == "":
            return None
        if not isinstance(value, dict):
            raise ApiError(
                "validation_error", f"Field {attribute['name']} must have start and end", 422
            )
        if attr_type == "date_range":
            start = _clean_date(value.get("start"), f"Field {attribute['name']} start")
            end = _clean_date(value.get("end"), f"Field {attribute['name']} end")
        else:
            start = _validate_range_datetime(value.get("start"), f"Field {attribute['name']} start")
            end = _validate_range_datetime(value.get("end"), f"Field {attribute['name']} end")
        if not start or not end or end < start:
            raise ApiError(
                "validation_error", f"Field {attribute['name']} has an invalid range", 422
            )
        result: dict[str, str] = {"start": start, "end": end}
        if value.get("timezone"):
            result["timezone"] = str(value["timezone"])[:80]
        return result
    if attr_type == "select":
        if value is None or value == "":
            return None
        option = str(value)
        if option not in attribute.get("config", {}).get("options", []):
            raise ApiError(
                "validation_error",
                f"Field {attribute['name']} has an unknown option",
                422,
            )
        return option
    if attr_type == "multi_select":
        if value is None or value == []:
            return None
        if not isinstance(value, list):
            raise ApiError(
                "validation_error", f"Field {attribute['name']} must be a list", 422
            )
        options = attribute.get("config", {}).get("options", [])
        cleaned: list[str] = []
        for item in value:
            option = str(item)
            if option not in options:
                raise ApiError(
                    "validation_error", f"Field {attribute['name']} has an unknown option", 422
                )
            if option not in cleaned:
                cleaned.append(option)
        return cleaned or None
    raise ApiError("validation_error", "Value is not scalar", 422)


def update_attribute(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    attribute_id: str,
    *,
    name: Any = None,
    attribute_type: Any = None,
    config: Any = None,
    position: Any = None,
) -> dict[str, Any]:
    _require_schema_editable(connection, app_id, database_id)
    row = require_attribute(connection, app_id, database_id, attribute_id)
    current = attribute_dict(row) or {}
    clean_name = (
        str(row["name"])
        if name is None
        else _clean_text(name, "name", max_length=80, required=True)
    )
    new_type = str(row["type"]) if attribute_type is None else str(attribute_type)
    raw_config = current["config"] if config is None and new_type == row["type"] else config
    clean_config = _validate_attribute_config(connection, app_id, database_id, new_type, raw_config)
    type_changed = new_type != row["type"]
    config_changed = clean_config != current["config"]
    key = str(row["key"])
    if type_changed or config_changed:
        if type_changed and new_type not in {"relation", "page_reference"}:
            has_refs = connection.execute(
                "SELECT 1 FROM database_relations WHERE attribute_id = ? LIMIT 1", (attribute_id,)
            ).fetchone() or connection.execute(
                "SELECT 1 FROM database_page_references WHERE attribute_id = ? LIMIT 1", (attribute_id,)
            ).fetchone()
            if has_refs:
                raise ApiError(
                    "conflict",
                    "Clear existing references before changing this field type",
                    409,
                )
        if new_type == "relation" and current["type"] == "relation" and clean_config.get("database_id") != current["config"].get("database_id"):
            if connection.execute(
                "SELECT 1 FROM database_relations WHERE attribute_id = ? LIMIT 1", (attribute_id,)
            ).fetchone():
                raise ApiError("conflict", "Clear existing relations before changing the target database", 409)
        if new_type in {"relation", "page_reference"} and current["type"] == new_type:
            if current["config"].get("multiple") and not clean_config.get("multiple"):
                if connection.execute(
                    """
                    SELECT 1 FROM database_relations WHERE attribute_id = ?
                    GROUP BY record_id HAVING COUNT(*) > 1 LIMIT 1
                    """,
                    (attribute_id,),
                ).fetchone() or connection.execute(
                    """
                    SELECT 1 FROM database_page_references WHERE attribute_id = ?
                    GROUP BY record_id HAVING COUNT(*) > 1 LIMIT 1
                    """,
                    (attribute_id,),
                ).fetchone():
                    raise ApiError("conflict", "Existing records have multiple references", 409)
        if new_type in {"text", "number", "checkbox", "date", "select", "multi_select"}:
            new_attr = {**current, "type": new_type, "config": clean_config}
            records = connection.execute(
                "SELECT values_json FROM database_records WHERE app_id = ? AND database_id = ?",
                (app_id, database_id),
            ).fetchall()
            for record_row in records:
                values = _json_object(record_row["values_json"])
                if key not in values or values[key] is None:
                    continue
                try:
                    _validate_scalar_value(new_attr, values[key])
                except ApiError:
                    raise ApiError(
                        "conflict",
                        f"Existing values do not match field {key}",
                        409,
                    ) from None
        if new_type == "relation" and connection.execute(
            "SELECT 1 FROM database_relations WHERE attribute_id = ? LIMIT 1", (attribute_id,)
        ).fetchone():
            target_db = clean_config.get("database_id")
            if connection.execute(
                """
                SELECT 1 FROM database_relations r
                JOIN database_records target ON target.id = r.target_record_id
                WHERE r.attribute_id = ? AND (target.database_id != ? OR target.deleted_at IS NOT NULL)
                LIMIT 1
                """,
                (attribute_id, target_db),
            ).fetchone():
                raise ApiError("conflict", "Existing relations do not match field configuration", 409)
    clean_position = int(row["position"]) if position is None else max(1, int(position))
    connection.execute(
        """
        UPDATE database_attributes
        SET name = ?, type = ?, config_json = ?, position = ?, updated_at = ?
        WHERE id = ? AND app_id = ? AND database_id = ?
        """,
        (
            clean_name,
            new_type,
            json.dumps(clean_config, sort_keys=True),
            clean_position,
            now_iso(),
            attribute_id,
            app_id,
            database_id,
        ),
    )
    from .indexing import reindex_database

    reindex_database(connection, app_id, database_id)
    return attribute_dict(require_attribute(connection, app_id, database_id, attribute_id)) or {}


def delete_attribute(
    connection: sqlite3.Connection, app_id: str, database_id: str, attribute_id: str
) -> dict[str, Any]:
    _require_schema_editable(connection, app_id, database_id)
    row = require_attribute(connection, app_id, database_id, attribute_id)
    data = attribute_dict(row) or {}
    key = str(row["key"])
    connection.execute(
        "DELETE FROM database_relations WHERE app_id = ? AND attribute_id = ?",
        (app_id, attribute_id),
    )
    connection.execute(
        "DELETE FROM database_page_references WHERE app_id = ? AND attribute_id = ?",
        (app_id, attribute_id),
    )
    for record_row in connection.execute(
        "SELECT id, values_json FROM database_records WHERE app_id = ? AND database_id = ?",
        (app_id, database_id),
    ).fetchall():
        values = _json_object(record_row["values_json"])
        if key in values:
            values.pop(key, None)
            connection.execute(
                "UPDATE database_records SET values_json = ? WHERE id = ?",
                (json.dumps(values, sort_keys=True), record_row["id"]),
            )
    connection.execute(
        "DELETE FROM database_attributes WHERE id = ? AND app_id = ? AND database_id = ?",
        (attribute_id, app_id, database_id),
    )
    from .indexing import reindex_database

    reindex_database(connection, app_id, database_id)
    return data


# ---- views ---------------------------------------------------------------


def view_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "database_id": row["database_id"],
        "name": row["name"],
        "type": row["type"],
        "config": _json_object(row["config_json"]),
        "position": int(row["position"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_views(connection: sqlite3.Connection, app_id: str, database_id: str) -> list[dict[str, Any]]:
    require_database(connection, app_id, database_id)
    rows = connection.execute(
        """
        SELECT * FROM database_views
        WHERE app_id = ? AND database_id = ?
        ORDER BY position ASC, created_at ASC, rowid ASC
        """,
        (app_id, database_id),
    ).fetchall()
    return [view_dict(row) or {} for row in rows]


def get_view(
    connection: sqlite3.Connection, app_id: str, database_id: str, view_id: str
) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT * FROM database_views
        WHERE id = ? AND app_id = ? AND database_id = ?
        """,
        (view_id, app_id, database_id),
    ).fetchone()


def require_view(
    connection: sqlite3.Connection, app_id: str, database_id: str, view_id: str
) -> sqlite3.Row:
    row = get_view(connection, app_id, database_id, view_id)
    if row is None:
        raise ApiError("not_found", "View not found", 404)
    return row


def _attribute_map(attributes: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(attr["key"]): attr for attr in attributes}


def _field_type(field: str, attributes: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any] | None]:
    if field == "title":
        return "text", None
    attr = attributes.get(field)
    if attr is None:
        raise ApiError("validation_error", f"Unknown field: {field}", 422, {"field": "field"})
    return str(attr["type"]), attr


FILTER_OPERATORS: dict[str, set[str]] = {
    "text": {"is", "is_not", "contains", "not_contains", "is_empty", "is_not_empty"},
    "number": {
        "is", "is_not", "greater_than", "greater_than_or_equal", "less_than",
        "less_than_or_equal", "is_empty", "is_not_empty",
    },
    "checkbox": {"is"},
    "date": {
        "is", "is_before", "is_after", "is_on_or_before", "is_on_or_after",
        "is_empty", "is_not_empty",
    },
    "select": {"is", "is_not", "is_empty", "is_not_empty"},
    "multi_select": {"contains", "not_contains", "is_empty", "is_not_empty"},
    "relation": {"has_record", "is_empty", "is_not_empty"},
    "page_reference": {"has_page", "is_empty", "is_not_empty"},
}


def _validate_filter(
    connection: sqlite3.Connection,
    app_id: str,
    attributes: dict[str, dict[str, Any]],
    raw: Any,
) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ApiError("validation_error", "Filter must be an object", 422, {"field": "filters"})
    field = str(raw.get("field") or "").strip()
    if not field:
        raise ApiError("validation_error", "Filter field is required", 422, {"field": "filters"})
    field_type, attr = _field_type(field, attributes)
    operator = str(raw.get("operator") or "").strip()
    if operator not in FILTER_OPERATORS[field_type]:
        raise ApiError("validation_error", f"Unsupported filter operator for {field}", 422, {"field": "filters"})
    value = raw.get("value")
    if operator in {"is_empty", "is_not_empty"}:
        return {"field": field, "operator": operator, "value": None}
    if field_type == "text":
        if not isinstance(value, str):
            raise ApiError("validation_error", "Filter value must be text", 422)
    elif field_type == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise ApiError("validation_error", "Filter value must be a number", 422)
    elif field_type == "checkbox":
        if not isinstance(value, bool):
            raise ApiError("validation_error", "Filter value must be a checkbox", 422)
    elif field_type == "date":
        value = _clean_date(value, "filter value")
    elif field_type == "select":
        if str(value) not in (attr or {}).get("config", {}).get("options", []):
            raise ApiError("validation_error", "Filter value must be a field option", 422)
    elif field_type == "multi_select":
        if str(value) not in (attr or {}).get("config", {}).get("options", []):
            raise ApiError("validation_error", "Filter value must be a field option", 422)
    elif field_type == "relation":
        if not str(value or "").strip():
            raise ApiError("validation_error", "Filter value must be a record id", 422)
        value = str(value)
    elif field_type == "page_reference":
        if not isinstance(value, dict) or not value.get("app_id") or not value.get("page_id"):
            raise ApiError("validation_error", "Page filter requires app_id and page_id", 422)
        value = {"app_id": str(value["app_id"]), "page_id": str(value["page_id"])}
    return {"field": field, "operator": operator, "value": value}


def _validate_sorts(attributes: dict[str, dict[str, Any]], raw: Any) -> list[dict[str, str]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > 5:
        raise ApiError("validation_error", "Sorts must be a list of up to 5 items", 422, {"field": "sorts"})
    sorts: list[dict[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ApiError("validation_error", "Sort must be an object", 422)
        field = str(item.get("field") or "").strip()
        _field_type(field, attributes)
        direction = str(item.get("direction") or "asc").strip().lower()
        if direction not in {"asc", "desc"}:
            raise ApiError("validation_error", "Sort direction must be asc or desc", 422)
        sorts.append({"field": field, "direction": direction})
    return sorts


def _validate_view_config(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    view_type: str,
    config: Any,
    attributes: list[dict[str, Any]],
) -> dict[str, Any]:
    if view_type not in VIEW_TYPES:
        raise ApiError("validation_error", "Unsupported view type", 422, {"field": "type"})
    if config is None:
        config = {}
    if not isinstance(config, dict):
        raise ApiError("validation_error", "View configuration must be an object", 422)
    attr_map = _attribute_map(attributes)
    fields = config.get("fields", [])
    if not isinstance(fields, list):
        raise ApiError("validation_error", "View fields must be a list", 422)
    clean_fields: list[str] = []
    for field in fields:
        key = str(field or "")
        _field_type(key, attr_map)
        if key != "title" and key not in clean_fields:
            clean_fields.append(key)
    if "title" in fields and "title" not in clean_fields:
        clean_fields.insert(0, "title")
    field_order_raw = config.get("field_order", [])
    if not isinstance(field_order_raw, list):
        raise ApiError("validation_error", "Field order must be a list", 422)
    field_order: list[str] = []
    for field in field_order_raw:
        key = str(field or "")
        _field_type(key, attr_map)
        if key != "title" and key not in field_order:
            field_order.append(key)
    filters_raw = config.get("filters", [])
    if not isinstance(filters_raw, list) or len(filters_raw) > 20:
        raise ApiError("validation_error", "Filters must be a list of up to 20 items", 422)
    filters = [_validate_filter(connection, app_id, attr_map, item) for item in filters_raw]
    sorts = _validate_sorts(attr_map, config.get("sorts", []))
    open_mode = str(config.get("open_mode") or "side")
    if open_mode not in OPEN_MODES:
        raise ApiError("validation_error", "Open mode must be side, center, or full", 422)
    group_by = config.get("group_by") or None
    if view_type == "board":
        group_by = str(group_by or "").strip()
        attr = attr_map.get(group_by)
        if attr is None or attr["type"] != "select":
            raise ApiError("validation_error", "Board view requires a select group field", 422, {"field": "group_by"})
    else:
        group_by = None
    date_field = config.get("date_field") or None
    if view_type == "calendar":
        date_field = str(date_field or "").strip()
        attr = attr_map.get(date_field)
        if attr is None or attr["type"] != "date":
            raise ApiError("validation_error", "Calendar view requires a date field", 422, {"field": "date_field"})
    else:
        date_field = None
    gallery_fields = config.get("gallery_fields", [])
    if not isinstance(gallery_fields, list):
        raise ApiError("validation_error", "Gallery fields must be a list", 422)
    clean_gallery: list[str] = []
    for field in gallery_fields:
        key = str(field or "")
        _field_type(key, attr_map)
        if key != "title" and key not in clean_gallery:
            clean_gallery.append(key)
    return {
        "fields": clean_fields,
        "field_order": field_order,
        "filters": filters,
        "sorts": sorts,
        "open_mode": open_mode,
        "group_by": group_by,
        "date_field": date_field,
        "gallery_fields": clean_gallery,
    }


def create_view(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    name: Any,
    view_type: Any,
    *,
    config: Any = None,
    position: int | None = None,
) -> dict[str, Any]:
    require_database(connection, app_id, database_id)
    clean_name = _clean_text(name, "name", max_length=80, required=True)
    clean_type = str(view_type or "").strip()
    attributes = list_attributes(connection, app_id, database_id)
    clean_config = _validate_view_config(
        connection, app_id, database_id, clean_type, config, attributes
    )
    if position is None:
        position = int(
            connection.execute(
                "SELECT COALESCE(MAX(position), 0) FROM database_views WHERE app_id = ? AND database_id = ?",
                (app_id, database_id),
            ).fetchone()[0]
        ) + 1
    view_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO database_views
            (id, app_id, database_id, name, type, config_json, position, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            view_id,
            app_id,
            database_id,
            clean_name,
            clean_type,
            json.dumps(clean_config, sort_keys=True),
            max(1, int(position)),
            now,
            now,
        ),
    )
    return view_dict(require_view(connection, app_id, database_id, view_id)) or {}


def update_view(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    view_id: str,
    *,
    name: Any = None,
    view_type: Any = None,
    config: Any = None,
    position: Any = None,
) -> dict[str, Any]:
    row = require_view(connection, app_id, database_id, view_id)
    current = view_dict(row) or {}
    clean_name = (
        str(row["name"])
        if name is None
        else _clean_text(name, "name", max_length=80, required=True)
    )
    new_type = str(row["type"]) if view_type is None else str(view_type)
    merged = dict(current["config"])
    if config is not None:
        if not isinstance(config, dict):
            raise ApiError("validation_error", "View configuration must be an object", 422)
        merged.update(config)
    attributes = list_attributes(connection, app_id, database_id)
    clean_config = _validate_view_config(
        connection, app_id, database_id, new_type, merged, attributes
    )
    clean_position = int(row["position"]) if position is None else max(1, int(position))
    connection.execute(
        """
        UPDATE database_views
        SET name = ?, type = ?, config_json = ?, position = ?, updated_at = ?
        WHERE id = ? AND app_id = ? AND database_id = ?
        """,
        (
            clean_name,
            new_type,
            json.dumps(clean_config, sort_keys=True),
            clean_position,
            now_iso(),
            view_id,
            app_id,
            database_id,
        ),
    )
    return view_dict(require_view(connection, app_id, database_id, view_id)) or {}


def delete_view(
    connection: sqlite3.Connection, app_id: str, database_id: str, view_id: str
) -> dict[str, Any]:
    row = require_view(connection, app_id, database_id, view_id)
    count = int(
        connection.execute(
            "SELECT COUNT(*) FROM database_views WHERE app_id = ? AND database_id = ?",
            (app_id, database_id),
        ).fetchone()[0]
    )
    if count <= 1:
        raise ApiError("conflict", "A database must keep at least one view", 409)
    data = view_dict(row) or {}
    connection.execute(
        "DELETE FROM database_views WHERE id = ? AND app_id = ? AND database_id = ?",
        (view_id, app_id, database_id),
    )
    return data


# ---- records -------------------------------------------------------------


def record_row_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "database_id": row["database_id"],
        "title": row["title"],
        "values": _json_object(row["values_json"]),
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "deleted_at": row["deleted_at"],
    }


def get_record_row(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    *,
    include_deleted: bool = False,
) -> sqlite3.Row | None:
    query = "SELECT * FROM database_records WHERE id = ? AND app_id = ?"
    if not include_deleted:
        query += " AND deleted_at IS NULL"
    return connection.execute(query, (record_id, app_id)).fetchone()


def require_record(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    *,
    include_deleted: bool = False,
) -> sqlite3.Row:
    row = get_record_row(connection, app_id, record_id, include_deleted=include_deleted)
    if row is None:
        raise ApiError("not_found", "Record not found", 404)
    return row


def load_raw_records(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    *,
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    query = """
        SELECT * FROM database_records
        WHERE app_id = ? AND database_id = ?
    """
    if not include_deleted:
        query += " AND deleted_at IS NULL"
    query += " ORDER BY created_at ASC, rowid ASC"
    rows = connection.execute(query, (app_id, database_id)).fetchall()
    attrs = list_attributes(connection, app_id, database_id)
    attr_key = {str(item["id"]): str(item["key"]) for item in attrs}
    records: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = {
            "row": row,
            "id": row["id"],
            "title": row["title"],
            "scalar": _json_object(row["values_json"]),
            "relations": {},
            "page_references": {},
        }
        records.append(item)
        by_id[str(row["id"])] = item
    if by_id:
        placeholders = ",".join("?" for _ in by_id)
        params = [app_id, database_id, *by_id.keys()]
        rel_rows = connection.execute(
            f"""
            SELECT record_id, attribute_id, target_record_id FROM database_relations
            WHERE app_id = ? AND database_id = ? AND record_id IN ({placeholders})
            ORDER BY record_id, attribute_id, position ASC, rowid ASC
            """,
            params,
        ).fetchall()
        for row in rel_rows:
            key = attr_key.get(str(row["attribute_id"]))
            if key:
                by_id[str(row["record_id"])]["relations"].setdefault(key, []).append(
                    str(row["target_record_id"])
                )
        page_rows = connection.execute(
            f"""
            SELECT record_id, attribute_id, target_app_id, target_page_id
            FROM database_page_references
            WHERE app_id = ? AND database_id = ? AND record_id IN ({placeholders})
            ORDER BY record_id, attribute_id, position ASC, rowid ASC
            """,
            params,
        ).fetchall()
        for row in page_rows:
            key = attr_key.get(str(row["attribute_id"]))
            if key:
                by_id[str(row["record_id"])]["page_references"].setdefault(key, []).append(
                    {
                        "app_id": str(row["target_app_id"]),
                        "page_id": str(row["target_page_id"]),
                    }
                )
    return records


def _normalize_values(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    actor_id: str,
    attributes: list[dict[str, Any]],
    values: Any,
) -> tuple[dict[str, Any], dict[str, list[str]], dict[str, list[dict[str, str]]]]:
    if values is None:
        values = {}
    if not isinstance(values, dict):
        raise ApiError("validation_error", "Record values must be an object", 422, {"field": "values"})
    attr_map = _attribute_map(attributes)
    scalar: dict[str, Any] = {}
    relations: dict[str, list[str]] = {}
    pages: dict[str, list[dict[str, str]]] = {}
    for key, raw_value in values.items():
        attr = attr_map.get(str(key))
        if attr is None:
            raise ApiError("validation_error", f"Unknown field: {key}", 422, {"field": "values"})
        attr_type = str(attr["type"])
        if attr_type == "relation":
            target_db = str(attr["config"].get("database_id") or "")
            multiple = bool(attr["config"].get("multiple", False))
            if raw_value is None or raw_value == "" or raw_value == []:
                relations[str(key)] = []
                continue
            if isinstance(raw_value, str):
                raw_items = [raw_value]
            elif isinstance(raw_value, list) and all(isinstance(item, str) for item in raw_value):
                raw_items = raw_value
            else:
                raise ApiError("validation_error", f"Field {attr['name']} must list record ids", 422)
            if not multiple and len(raw_items) > 1:
                raise ApiError("validation_error", f"Field {attr['name']} accepts one record", 422)
            clean: list[str] = []
            for target_id in raw_items:
                target = connection.execute(
                    """
                    SELECT id FROM database_records
                    WHERE id = ? AND app_id = ? AND database_id = ? AND deleted_at IS NULL
                    """,
                    (str(target_id), app_id, target_db),
                ).fetchone()
                if target is None:
                    raise ApiError(
                        "validation_error", f"Related record for {attr['name']} was not found", 422
                    )
                if str(target_id) not in clean:
                    clean.append(str(target_id))
            relations[str(key)] = clean
        elif attr_type == "page_reference":
            multiple = bool(attr["config"].get("multiple", False))
            if raw_value is None or raw_value == "" or raw_value == []:
                pages[str(key)] = []
                continue
            if isinstance(raw_value, dict):
                raw_items = [raw_value]
            elif isinstance(raw_value, list):
                raw_items = raw_value
            else:
                raise ApiError("validation_error", f"Field {attr['name']} must list page references", 422)
            if not multiple and len(raw_items) > 1:
                raise ApiError("validation_error", f"Field {attr['name']} accepts one page", 422)
            clean_pages: list[dict[str, str]] = []
            seen: set[tuple[str, str]] = set()
            for raw_ref in raw_items:
                ref = references.validate_page_reference(connection, actor_id, raw_ref)
                pair = (ref["app_id"], ref["page_id"])
                if pair not in seen:
                    seen.add(pair)
                    clean_pages.append(ref)
            pages[str(key)] = clean_pages
        elif attr_type == "rollup":
            continue
        else:
            scalar[str(key)] = _validate_scalar_value(attr, raw_value)
    return scalar, relations, pages


def _replace_relation_rows(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    record_id: str,
    attr_id: str,
    target_ids: list[str],
) -> None:
    connection.execute(
        "DELETE FROM database_relations WHERE app_id = ? AND record_id = ? AND attribute_id = ?",
        (app_id, record_id, attr_id),
    )
    for index, target_id in enumerate(target_ids, start=1):
        connection.execute(
            """
            INSERT INTO database_relations
                (id, app_id, database_id, record_id, attribute_id, target_record_id, position)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (new_id(), app_id, database_id, record_id, attr_id, target_id, index),
        )


def _replace_page_rows(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    record_id: str,
    attr_id: str,
    page_refs: list[dict[str, str]],
) -> None:
    connection.execute(
        "DELETE FROM database_page_references WHERE app_id = ? AND record_id = ? AND attribute_id = ?",
        (app_id, record_id, attr_id),
    )
    for index, ref in enumerate(page_refs, start=1):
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
                database_id,
                record_id,
                attr_id,
                ref["app_id"],
                ref["page_id"],
                index,
            ),
        )


def _snapshot_if_active(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    actor_id: str,
    reason: str,
) -> None:
    from flask import has_app_context

    if not has_app_context():
        return
    try:
        from .revisions import snapshot_record

        snapshot_record(connection, app_id, record_id, actor_id, reason, coalesce=False)
    except (ApiError, ImportError):
        return


def serialize_record(
    connection: sqlite3.Connection,
    app_id: str,
    raw: dict[str, Any],
    attributes: list[dict[str, Any]],
    actor_id: str,
) -> dict[str, Any]:
    values = dict(raw["scalar"])
    attr_by_key = {str(item["key"]): item for item in attributes}
    relation_targets: list[str] = []
    for key in raw["relations"]:
        relation_targets.extend(raw["relations"][key])
    relation_titles: dict[str, tuple[str, bool]] = {}
    unique_targets = list(dict.fromkeys(relation_targets))
    for index in range(0, len(unique_targets), 400):
        batch = unique_targets[index : index + 400]
        placeholders = ",".join("?" for _ in batch)
        rows = connection.execute(
            f"""
            SELECT id, title, deleted_at FROM database_records
            WHERE app_id = ? AND id IN ({placeholders})
            """,
            (app_id, *batch),
        ).fetchall()
        for row in rows:
            relation_titles[str(row["id"])] = (str(row["title"]), row["deleted_at"] is None)
    for key, target_ids in raw["relations"].items():
        attr = attr_by_key.get(key)
        if attr is None:
            continue
        resolved = []
        for target_id in target_ids:
            title, available = relation_titles.get(target_id, ("", False))
            if available:
                resolved.append({"id": target_id, "title": title, "unavailable": False})
            else:
                resolved.append({"id": target_id, "unavailable": True})
        values[key] = resolved
    for key, attr in attr_by_key.items():
        if attr["type"] != "rollup":
            continue
        config = attr.get("config") or {}
        relation_field = str(config.get("relation_field") or "")
        target_field = str(config.get("target_field") or "")
        target_ids = raw["relations"].get(relation_field, [])
        aggregation = str(config.get("aggregation") or "count")
        if aggregation == "count":
            values[key] = len(target_ids)
            continue
        completed = 0
        for target_id in target_ids:
            target = connection.execute(
                "SELECT values_json FROM database_records WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
                (target_id, app_id),
            ).fetchone()
            if target is None:
                continue
            target_values = _json_object(target["values_json"])
            value = target_values.get(target_field)
            if value in {"finished", True, 1, "done"}:
                completed += 1
        values[key] = round(completed / len(target_ids), 4) if target_ids else 0
    for key, refs in raw["page_references"].items():
        if key not in attr_by_key:
            continue
        resolved_pages = []
        for ref in refs:
            resolved = references.resolve_page_reference(
                connection, actor_id, ref["app_id"], ref["page_id"]
            )
            if resolved.get("unavailable"):
                resolved_pages.append({"unavailable": True})
            else:
                resolved_pages.append(resolved)
        values[key] = resolved_pages
    row = raw["row"]
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "database_id": row["database_id"],
        "title": row["title"],
        "values": values,
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def get_record(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    actor_id: str,
    *,
    include_deleted: bool = False,
) -> dict[str, Any]:
    row = require_record(connection, app_id, record_id, include_deleted=include_deleted)
    raw_list = load_raw_records(connection, app_id, str(row["database_id"]), include_deleted=include_deleted)
    raw = next((item for item in raw_list if item["id"] == record_id), None)
    if raw is None:
        raise ApiError("not_found", "Record not found", 404)
    attributes = list_attributes(connection, app_id, str(row["database_id"]))
    return serialize_record(connection, app_id, raw, attributes, actor_id)


def create_record(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    actor_id: str,
    title: Any,
    values: Any = None,
) -> dict[str, Any]:
    require_database(connection, app_id, database_id)
    clean_title = _clean_text(title, "title", max_length=200, required=True)
    attributes = list_attributes(connection, app_id, database_id)
    scalar, relations, pages = _normalize_values(
        connection, app_id, database_id, actor_id, attributes, values or {}
    )
    record_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO database_records
            (id, app_id, database_id, title, values_json, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record_id,
            app_id,
            database_id,
            clean_title,
            json.dumps(scalar, sort_keys=True),
            actor_id,
            now,
            now,
        ),
    )
    attr_by_key = {str(item["key"]): str(item["id"]) for item in attributes}
    for key, target_ids in relations.items():
        _replace_relation_rows(
            connection, app_id, database_id, record_id, attr_by_key[key], target_ids
        )
    for key, refs in pages.items():
        _replace_page_rows(
            connection, app_id, database_id, record_id, attr_by_key[key], refs
        )
    from .indexing import index_record

    index_record(connection, app_id, record_id)
    _snapshot_if_active(connection, app_id, record_id, actor_id, "created")
    return get_record(connection, app_id, record_id, actor_id)


def update_record(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    actor_id: str,
    *,
    title: Any = None,
    values: Any = None,
    snapshot: bool = True,
) -> dict[str, Any]:
    row = require_record(connection, app_id, record_id)
    database_id = str(row["database_id"])
    require_database(connection, app_id, database_id)
    attributes = list_attributes(connection, app_id, database_id)
    attr_by_key = {str(item["key"]): item for item in attributes}
    updates: dict[str, Any] = {}
    relation_updates: dict[str, list[str]] = {}
    page_updates: dict[str, list[dict[str, str]]] = {}
    if values is not None:
        if not isinstance(values, dict):
            raise ApiError("validation_error", "Record values must be an object", 422)
        scalar_in, rel_in, page_in = _normalize_values(
            connection, app_id, database_id, actor_id, attributes, values
        )
        for key in values:
            attr = attr_by_key.get(str(key))
            if attr is None:
                continue
            if attr["type"] == "relation":
                relation_updates[str(key)] = rel_in.get(str(key), [])
            elif attr["type"] == "page_reference":
                page_updates[str(key)] = page_in.get(str(key), [])
            else:
                updates[str(key)] = scalar_in.get(str(key))
    clean_title = row["title"] if title is None else _clean_text(title, "title", max_length=200, required=True)
    current_values = _json_object(row["values_json"])
    for key, value in updates.items():
        if value is None:
            current_values.pop(key, None)
        else:
            current_values[key] = value
    connection.execute(
        """
        UPDATE database_records
        SET title = ?, values_json = ?, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (clean_title, json.dumps(current_values, sort_keys=True), now_iso(), record_id, app_id),
    )
    for key, target_ids in relation_updates.items():
        _replace_relation_rows(
            connection, app_id, database_id, record_id, str(attr_by_key[key]["id"]), target_ids
        )
    for key, refs in page_updates.items():
        _replace_page_rows(
            connection, app_id, database_id, record_id, str(attr_by_key[key]["id"]), refs
        )
    from .indexing import index_record

    index_record(connection, app_id, record_id)
    if snapshot:
        _snapshot_if_active(connection, app_id, record_id, actor_id, "updated")
    return get_record(connection, app_id, record_id, actor_id)


def restore_record_data(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    actor_id: str,
    data: dict[str, Any],
) -> dict[str, Any]:
    """Apply a historical snapshot with current schema validation."""
    row = require_record(connection, app_id, record_id)
    database_id = str(row["database_id"])
    attributes = list_attributes(connection, app_id, database_id)
    values: dict[str, Any] = {}
    scalar_values = data.get("values") if isinstance(data.get("values"), dict) else {}
    values.update(scalar_values)
    relations = data.get("relations") if isinstance(data.get("relations"), dict) else {}
    values.update(relations)
    page_refs = data.get("page_references") if isinstance(data.get("page_references"), dict) else {}
    values.update(page_refs)
    try:
        normalized_scalar, normalized_relations, normalized_pages = _normalize_values(
            connection, app_id, database_id, actor_id, attributes, values
        )
    except ApiError as error:
        raise ApiError("conflict", f"Revision is incompatible with the current schema: {error.message}", 409) from None
    title = _clean_text(data.get("title"), "title", max_length=200, required=True)
    attr_by_key = {str(item["key"]): str(item["id"]) for item in attributes}
    connection.execute(
        "DELETE FROM database_relations WHERE app_id = ? AND record_id = ?",
        (app_id, record_id),
    )
    connection.execute(
        "DELETE FROM database_page_references WHERE app_id = ? AND record_id = ?",
        (app_id, record_id),
    )
    connection.execute(
        """
        UPDATE database_records
        SET title = ?, values_json = ?, updated_at = ?, deleted_at = NULL, deleted_by = NULL
        WHERE id = ? AND app_id = ?
        """,
        (title, json.dumps(normalized_scalar, sort_keys=True), now_iso(), record_id, app_id),
    )
    for key, target_ids in normalized_relations.items():
        _replace_relation_rows(
            connection, app_id, database_id, record_id, attr_by_key[key], target_ids
        )
    for key, refs in normalized_pages.items():
        _replace_page_rows(
            connection, app_id, database_id, record_id, attr_by_key[key], refs
        )
    from .indexing import index_record

    index_record(connection, app_id, record_id)
    return get_record(connection, app_id, record_id, actor_id)
