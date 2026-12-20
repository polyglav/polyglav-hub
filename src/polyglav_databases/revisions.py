from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from polyglav_hub.domain.apps import get_membership
from polyglav_hub.domain.clock import now_iso
from polyglav_hub.domain.revisions import get_revision, list_revisions, record_revision
from polyglav_hub.errors import ApiError

from . import services

REVISION_TARGET = "databases.record"
REVISION_WINDOW_SECONDS = 60


def _record_exists(connection: sqlite3.Connection, app_id: str, record_id: str) -> bool:
    return services.get_record_row(connection, app_id, record_id) is not None


def _record_access(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    user_id: str,
) -> bool:
    return get_membership(connection, app_id, user_id) is not None


def _record_snapshot_data(
    connection: sqlite3.Connection, app_id: str, record_id: str
) -> dict[str, Any]:
    row = services.require_record(connection, app_id, record_id)
    database_id = str(row["database_id"])
    attrs = services.list_attributes(connection, app_id, database_id)
    attr_key = {str(item["id"]): str(item["key"]) for item in attrs}
    relations: dict[str, list[str]] = {}
    for rel in connection.execute(
        """
        SELECT attribute_id, target_record_id FROM database_relations
        WHERE app_id = ? AND record_id = ?
        ORDER BY attribute_id, position ASC, rowid ASC
        """,
        (app_id, record_id),
    ).fetchall():
        key = attr_key.get(str(rel["attribute_id"]))
        if key:
            relations.setdefault(key, []).append(str(rel["target_record_id"]))
    pages: dict[str, list[dict[str, str]]] = {}
    for ref in connection.execute(
        """
        SELECT attribute_id, target_app_id, target_page_id FROM database_page_references
        WHERE app_id = ? AND record_id = ?
        ORDER BY attribute_id, position ASC, rowid ASC
        """,
        (app_id, record_id),
    ).fetchall():
        key = attr_key.get(str(ref["attribute_id"]))
        if key:
            pages.setdefault(key, []).append(
                {"app_id": str(ref["target_app_id"]), "page_id": str(ref["target_page_id"])}
            )
    return {
        "title": str(row["title"]),
        "values": services._json_object(row["values_json"]),
        "relations": relations,
        "page_references": pages,
    }


def _within_window(created_at: str) -> bool:
    try:
        created = datetime.fromisoformat(created_at)
    except ValueError:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created).total_seconds() <= REVISION_WINDOW_SECONDS


def snapshot_record(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    actor_id: str,
    reason: str = "updated",
    *,
    coalesce: bool = False,
    kind: str = "minor",
    label: str = "",
) -> dict[str, Any]:
    data = _record_snapshot_data(connection, app_id, record_id)
    clean_reason = str(reason or "")[:500]
    if coalesce and kind == "minor":
        latest = connection.execute(
            """
            SELECT * FROM revisions
            WHERE app_id = ? AND target_type = ? AND target_id = ?
            ORDER BY revision_number DESC LIMIT 1
            """,
            (app_id, REVISION_TARGET, record_id),
        ).fetchone()
        if (
            latest is not None
            and latest["kind"] == "minor"
            and latest["actor_id"] == actor_id
            and latest["reason"] == clean_reason
            and _within_window(str(latest["created_at"]))
        ):
            connection.execute(
                "UPDATE revisions SET data_json = ? WHERE id = ?",
                (json.dumps(data, sort_keys=True), latest["id"]),
            )
            return get_revision(connection, str(latest["id"])) or {}
    return record_revision(
        connection, app_id, REVISION_TARGET, record_id, data, actor_id, clean_reason,
        kind=kind, label=label,
    )


def restore_record_revision(
    connection: sqlite3.Connection, revision: dict[str, Any]
) -> dict[str, Any]:
    app_id = str(revision["app_id"])
    record_id = str(revision["target_id"])
    data = revision.get("data")
    if not isinstance(data, dict):
        raise ApiError("validation_error", "Revision snapshot is invalid", 422)
    row = services.require_record(connection, app_id, record_id)
    actor_id = str(revision.get("actor_id") or row["created_by"])
    snapshot_record(
        connection,
        app_id,
        record_id,
        actor_id,
        "before restore",
        coalesce=False,
    )
    restored = services.restore_record_data(
        connection, app_id, record_id, actor_id, data
    )
    return {"record": restored}


def _display_value(value: Any) -> str:
    if value is None or value == "" or value == []:
        return "none"
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    return str(value)


def record_revision_changes(
    current: dict[str, Any],
    previous: dict[str, Any] | None,
    attributes: list[dict[str, Any]] | None = None,
) -> list[str]:
    if previous is None:
        return ["Initial version"]
    names = {str(item["key"]): str(item["name"]) for item in attributes or [] if isinstance(item, dict)}
    current_data = current.get("data") or {}
    previous_data = previous.get("data") or {}
    changes: list[str] = []
    if current_data.get("title") != previous_data.get("title"):
        changes.append(
            f"Title: {_display_value(previous_data.get('title'))} → {_display_value(current_data.get('title'))}"
        )
    current_values = current_data.get("values") or {}
    previous_values = previous_data.get("values") or {}
    for key in sorted(set(current_values) | set(previous_values)):
        if current_values.get(key) != previous_values.get(key):
            name = names.get(str(key), str(key))
            changes.append(
                f"{name}: {_display_value(previous_values.get(key))} → {_display_value(current_values.get(key))}"
            )
    for key in ("relations", "page_references"):
        if (current_data.get(key) or {}) != (previous_data.get(key) or {}):
            changes.append(f"{key.replace('_', ' ').capitalize()} changed")
    return changes or ["No changes"]


def record_revision_handler() -> dict[str, Any]:
    return {
        "key": REVISION_TARGET,
        "exists": _record_exists,
        "can_access": _record_access,
        "restore": restore_record_revision,
    }


def history_records(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    services.require_record(connection, app_id, record_id)
    return list_revisions(
        connection, app_id, REVISION_TARGET, record_id, limit=limit, offset=offset
    )
