from __future__ import annotations

import json
import sqlite3
from typing import Any

from flask import current_app, has_app_context

from ..errors import ApiError
from .apps import require_app
from .clock import new_id, now_iso


def revision_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    try:
        data = json.loads(row["data_json"])
    except (TypeError, ValueError):
        data = None
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "target_type": row["target_type"],
        "target_id": row["target_id"],
        "revision_number": int(row["revision_number"]),
        "data": data,
        "actor_id": row["actor_id"],
        "reason": row["reason"],
        "kind": row["kind"] if "kind" in row.keys() else "minor",
        "label": row["label"] if "label" in row.keys() else "",
        "created_at": row["created_at"],
    }


def _handler(target_type: str) -> dict[str, Any]:
    if not target_type:
        raise ApiError("validation_error", "Revision target type is required", 422, {"field": "target_type"})
    if not has_app_context():
        raise ApiError("validation_error", "Revision handler is unavailable", 422, {"field": "target_type"})
    registry = current_app.extensions.get("extensions")
    record = registry.get_active_contribution("revision_handlers", target_type) if registry else None
    if record is None:
        raise ApiError(
            "validation_error",
            "Unknown or inactive revision target",
            422,
            {"field": "target_type"},
        )
    handler = record["value"]
    if not isinstance(handler, dict) or not callable(handler.get("exists")) or not callable(handler.get("restore")):
        raise ApiError("validation_error", "Revision handler is invalid", 422, {"field": "target_type"})
    return handler


def _check_target(
    connection: sqlite3.Connection,
    app_id: str,
    target_type: str,
    target_id: str,
    actor_id: str | None,
) -> dict[str, Any]:
    handler = _handler(target_type)
    if not str(target_id or "").strip():
        raise ApiError("validation_error", "Revision target id is required", 422, {"field": "target_id"})
    if not handler["exists"](connection, app_id, target_id):
        raise ApiError("not_found", "Revision target not found", 404)
    can_access = handler.get("can_access")
    if callable(can_access) and actor_id:
        try:
            allowed = bool(can_access(connection, app_id, target_id, actor_id))
        except Exception:  # noqa: BLE001 - handler failure denies access
            allowed = False
        if not allowed:
            raise ApiError("forbidden", "You cannot access this revision target", 403)
    return handler


def record_revision(
    connection: sqlite3.Connection,
    app_id: str,
    target_type: str,
    target_id: str,
    data: Any,
    actor_id: str | None = None,
    reason: str = "",
    kind: str = "minor",
    label: str = "",
) -> dict[str, Any]:
    require_app(connection, app_id)
    clean_type = str(target_type or "").strip()
    clean_target = str(target_id or "").strip()
    _check_target(connection, app_id, clean_type, clean_target, actor_id)
    clean_kind = str(kind or "minor").strip()
    if clean_kind not in {"minor", "major"}:
        raise ApiError("validation_error", "Revision kind must be minor or major", 422, {"field": "kind"})
    clean_label = str(label or "").strip()[:200]
    try:
        payload = json.dumps(data, sort_keys=True)
    except (TypeError, ValueError):
        raise ApiError("validation_error", "Revision data must be JSON", 422, {"field": "data"}) from None
    number = int(
        connection.execute(
            """
            SELECT COALESCE(MAX(revision_number), 0) FROM revisions
            WHERE app_id = ? AND target_type = ? AND target_id = ?
            """,
            (app_id, clean_type, clean_target),
        ).fetchone()[0]
    ) + 1
    revision_id = new_id()
    connection.execute(
        """
        INSERT INTO revisions
            (id, app_id, target_type, target_id, revision_number, data_json,
             actor_id, reason, kind, label, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            revision_id,
            app_id,
            clean_type,
            clean_target,
            number,
            payload,
            actor_id,
            str(reason or "")[:500],
            clean_kind,
            clean_label,
            now_iso(),
        ),
    )
    return get_revision(connection, revision_id) or {}


def version_labels(revisions: list[dict[str, Any]]) -> dict[str, str]:
    ordered = sorted(revisions, key=lambda item: int(item.get("revision_number") or 0))
    labels: dict[str, str] = {}
    major = 1
    minor = 0
    for item in ordered:
        if item.get("kind") == "major":
            major += 1
            minor = 0
            labels[str(item["id"])] = f"{major}.0"
        else:
            minor += 1
            labels[str(item["id"])] = f"{major}.{minor}"
    return labels


def _attach_version_labels(
    connection: sqlite3.Connection,
    app_id: str,
    target_type: str,
    target_id: str,
    revisions: list[dict[str, Any]],
) -> None:
    rows = connection.execute(
        """
        SELECT id, kind, revision_number FROM revisions
        WHERE app_id = ? AND target_type = ? AND target_id = ?
        ORDER BY revision_number ASC, id ASC
        """,
        (app_id, str(target_type), str(target_id)),
    ).fetchall()
    labels = version_labels([dict(row) for row in rows])
    for revision in revisions:
        revision["version_label"] = labels.get(str(revision["id"]), "1.0")


def get_revision(connection: sqlite3.Connection, revision_id: str) -> dict[str, Any] | None:
    revision = revision_dict(
        connection.execute("SELECT * FROM revisions WHERE id = ?", (revision_id,)).fetchone()
    )
    if revision is not None:
        _attach_version_labels(
            connection,
            str(revision["app_id"]),
            str(revision["target_type"]),
            str(revision["target_id"]),
            [revision],
        )
    return revision


def list_revisions(
    connection: sqlite3.Connection,
    app_id: str,
    target_type: str,
    target_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    require_app(connection, app_id)
    rows = connection.execute(
        """
        SELECT * FROM revisions
        WHERE app_id = ? AND target_type = ? AND target_id = ?
        ORDER BY revision_number DESC, id DESC
        LIMIT ? OFFSET ?
        """,
        (app_id, str(target_type), str(target_id), max(1, min(int(limit), 200)), max(0, int(offset))),
    ).fetchall()
    revisions = [revision_dict(row) or {} for row in rows]
    _attach_version_labels(connection, app_id, target_type, target_id, revisions)
    return revisions


def promote_revision(
    connection: sqlite3.Connection,
    app_id: str,
    revision_id: str,
    *,
    label: str = "",
) -> dict[str, Any]:
    revision = get_revision(connection, revision_id)
    if revision is None or revision["app_id"] != app_id:
        raise ApiError("not_found", "Revision not found", 404)
    connection.execute(
        "UPDATE revisions SET kind = 'major', label = ? WHERE id = ? AND app_id = ?",
        (str(label or "").strip()[:200], revision_id, app_id),
    )
    return get_revision(connection, revision_id) or {}


def restore_revision(
    connection: sqlite3.Connection,
    app_id: str,
    revision_id: str,
    *,
    actor_id: str | None = None,
) -> dict[str, Any]:
    revision = get_revision(connection, revision_id)
    if revision is None or revision["app_id"] != app_id:
        raise ApiError("not_found", "Revision not found", 404)
    handler = _check_target(
        connection,
        app_id,
        revision["target_type"],
        revision["target_id"],
        actor_id,
    )
    result = handler["restore"](connection, revision)
    return {"restored": True, "revision": revision, "result": result}
