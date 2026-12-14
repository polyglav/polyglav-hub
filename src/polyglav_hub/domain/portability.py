from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path
from typing import Any

from flask import current_app, has_app_context

from ..errors import ApiError
from .apps import require_app
from .clock import now_iso
from .files import resolve_storage_path

ARCHIVE_FORMAT = 1
EXCLUDED_ITEMS = (
    "secrets",
    "sessions",
    "api_tokens",
    "notifications",
    "invitations",
    "audit_log",
    "trash",
)


def _rows(connection: sqlite3.Connection, query: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    return [dict(row) for row in connection.execute(query, params).fetchall()]


def active_export_hooks() -> list[tuple[str, dict[str, Any]]]:
    if not has_app_context():
        return []
    registry = current_app.extensions.get("extensions")
    if registry is None:
        return []
    hooks: list[tuple[str, dict[str, Any]]] = []
    for item in registry.active_contributions("export_handlers"):
        handler = item["value"]
        if isinstance(handler, dict) and callable(handler.get("export")):
            hooks.append((str(item["key"]), handler))
    return hooks


def export_app_archive(
    connection: sqlite3.Connection,
    app_id: str,
    *,
    data_dir: str | Path,
) -> bytes:
    app_row = require_app(connection, app_id)
    from ..extensions.catalog import get_app_definition, get_package

    definition = get_app_definition(connection, str(app_row["definition_key"]))
    if definition is None:
        raise ApiError("conflict", "App definition metadata is unavailable", 409)
    package = get_package(connection, definition["package_key"])
    app_data = {
        "name": app_row["name"],
        "slug": app_row["slug"],
        "description": app_row["description"],
        "join_policy": app_row["join_policy"],
        "definition_key": app_row["definition_key"],
        "definition_version": app_row["definition_version"],
        "created_at": app_row["created_at"],
    }
    settings = []
    for row in _rows(connection, "SELECT key, value FROM app_settings WHERE app_id = ? ORDER BY key", (app_id,)):
        try:
            value = json.loads(row["value"])
        except (TypeError, ValueError):
            continue
        settings.append({"key": row["key"], "value": value})
    memberships = _rows(
        connection,
        """
        SELECT memberships.user_id, memberships.role, memberships.created_at,
               users.email, users.display_name
        FROM memberships JOIN users ON users.id = memberships.user_id
        WHERE memberships.app_id = ?
        ORDER BY memberships.created_at ASC, memberships.user_id ASC
        """,
        (app_id,),
    )
    access_requests = _rows(
        connection,
        """
        SELECT app_access_requests.id, app_access_requests.status,
               app_access_requests.message, app_access_requests.created_at,
               app_access_requests.decided_at,
               requester.email AS requester_email,
               decider.email AS decided_by_email
        FROM app_access_requests
        JOIN users AS requester ON requester.id = app_access_requests.user_id
        LEFT JOIN users AS decider ON decider.id = app_access_requests.decided_by
        WHERE app_access_requests.app_id = ?
        ORDER BY app_access_requests.created_at ASC, app_access_requests.id ASC
        """,
        (app_id,),
    )
    visibility = _rows(
        connection,
        """
        SELECT users.email, app_visibility.visible
        FROM app_visibility JOIN users ON users.id = app_visibility.user_id
        WHERE app_visibility.app_id = ? ORDER BY users.email
        """,
        (app_id,),
    )
    comment_rows = _rows(
        connection,
        """
        SELECT comments.*, users.email AS author_email
        FROM comments JOIN users ON users.id = comments.author_id
        WHERE comments.app_id = ? AND comments.deleted_at IS NULL
        ORDER BY comments.created_at ASC, comments.rowid ASC
        """,
        (app_id,),
    )
    comments = []
    for row in comment_rows:
        attachments = [
            item["file_id"]
            for item in connection.execute(
                "SELECT file_id FROM comment_attachments WHERE comment_id = ? ORDER BY file_id",
                (row["id"],),
            ).fetchall()
        ]
        mentions = [
            item["email"]
            for item in connection.execute(
                "SELECT users.email FROM comment_mentions JOIN users ON users.id = comment_mentions.user_id WHERE comment_mentions.comment_id = ? ORDER BY users.email",
                (row["id"],),
            ).fetchall()
        ]
        comments.append(
            {
                "id": row["id"],
                "target_type": row["target_type"],
                "target_id": row["target_id"],
                "anchor": json.loads(row["anchor_json"] or "{}"),
                "parent_id": row["parent_id"],
                "author_email": row["author_email"],
                "body": row["body"],
                "status": row["status"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "attachment_ids": attachments,
                "mention_emails": mentions,
            }
        )
    revisions = _rows(
        connection,
        """
        SELECT revisions.id, revisions.target_type, revisions.target_id,
               revisions.revision_number, revisions.data_json, revisions.reason,
               revisions.created_at, users.email AS actor_email
        FROM revisions LEFT JOIN users ON users.id = revisions.actor_id
        WHERE revisions.app_id = ?
        ORDER BY revisions.created_at ASC, revisions.id ASC
        """,
        (app_id,),
    )
    for item in revisions:
        try:
            item["data"] = json.loads(item.pop("data_json"))
        except (TypeError, ValueError):
            item["data"] = None
    file_rows = _rows(
        connection,
        """
        SELECT files.*, users.email AS uploaded_by_email
        FROM files JOIN users ON users.id = files.uploaded_by
        WHERE files.app_id = ? AND files.deleted_at IS NULL
        ORDER BY files.created_at ASC, files.id ASC
        """,
        (app_id,),
    )
    file_records = []
    file_blobs: dict[str, bytes] = {}
    for row in file_rows:
        path = resolve_storage_path(data_dir, row["storage_path"])
        if not path.is_file():
            raise ApiError("conflict", f"Stored file is missing: {row['filename']}", 409)
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest != row["sha256"]:
            raise ApiError("conflict", f"Stored file checksum mismatch: {row['filename']}", 409)
        file_records.append(
            {
                "id": row["id"],
                "filename": row["filename"],
                "content_type": row["content_type"],
                "size_bytes": int(row["size_bytes"]),
                "sha256": digest,
                "created_at": row["created_at"],
                "uploaded_by_email": row["uploaded_by_email"],
            }
        )
        file_blobs[row["id"]] = content
    extensions: dict[str, Any] = {}
    for hook_key, handler in active_export_hooks():
        try:
            extensions[hook_key] = handler["export"](connection, app_id)
        except ApiError:
            raise
        except Exception as error:  # noqa: BLE001 - isolate export hook failures
            raise ApiError(
                "upstream_error",
                f"Export hook {hook_key} failed: {error}",
                502,
            ) from error
    data = {
        "app": app_data,
        "settings": settings,
        "memberships": [
            {
                "email": item["email"],
                "display_name": item["display_name"],
                "role": item["role"],
                "created_at": item["created_at"],
            }
            for item in memberships
        ],
        "access_requests": access_requests,
        "visibility": visibility,
        "comments": comments,
        "revisions": revisions,
        "files": file_records,
        "extensions": extensions,
    }
    manifest = {
        "format": ARCHIVE_FORMAT,
        "exported_at": now_iso(),
        "definition_key": definition["key"],
        "definition_version": definition["version"],
        "package_key": definition["package_key"],
        "package_version": package["version"] if package else "",
        "file_count": len(file_records),
        "excluded": list(EXCLUDED_ITEMS),
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, sort_keys=True, indent=2))
        archive.writestr("data.json", json.dumps(data, sort_keys=True, indent=2))
        for file_id, content in file_blobs.items():
            archive.writestr(f"files/{file_id}", content)
    return buffer.getvalue()
