from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from flask import current_app, has_app_context

from ..errors import ApiError
from .apps import app_dict, get_membership, require_app
from .files import resolve_storage_path
from .permissions import require_permission


def _active_uninstall_hooks(
    connection: sqlite3.Connection,
    app_id: str,
) -> list[dict[str, Any]]:
    if not has_app_context():
        return []
    registry = current_app.extensions.get("extensions")
    if registry is None:
        return []
    from ..extensions.dependencies import app_package_keys

    allowed = app_package_keys(connection, app_id)
    hooks = []
    for item in registry.active_contributions("uninstall_handlers"):
        if str(item.get("package_key") or "") not in allowed:
            continue
        handler = item["value"]
        if not isinstance(handler, dict) or not callable(handler.get("cleanup")):
            raise ApiError(
                "validation_error",
                f"Uninstall handler {item['key']} is invalid",
                422,
            )
        hooks.append(handler)
    return hooks


def remove_file_blobs(data_dir: str | Path, storage_paths: list[str]) -> None:
    for storage_path in storage_paths:
        try:
            path = resolve_storage_path(data_dir, storage_path)
        except ApiError:
            continue
        path.unlink(missing_ok=True)


def uninstall_app(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    *,
    confirm_slug: Any,
    archive_confirmed: Any,
) -> dict[str, Any]:
    app_row = require_app(connection, app_id)
    membership = get_membership(connection, app_id, actor_id)
    if membership is None:
        raise ApiError("forbidden", "You do not have access to this app", 403)
    require_permission(str(membership["role"]), "app.delete")
    if str(confirm_slug or "").strip().lower() != str(app_row["slug"]):
        raise ApiError(
            "validation_error",
            "Type the exact app slug to confirm uninstall",
            422,
            {"field": "confirm_slug"},
        )
    if archive_confirmed is not True:
        raise ApiError(
            "validation_error",
            "Confirm that the archive was exported before uninstalling",
            422,
            {"field": "archive_confirmed"},
        )
    result_app = app_dict(app_row) or {}
    for hook in _active_uninstall_hooks(connection, app_id):
        try:
            hook["cleanup"](connection, app_id)
        except ApiError:
            raise
        except Exception as error:  # noqa: BLE001 - abort uninstall on hook failure
            raise ApiError(
                "upstream_error",
                f"Uninstall cleanup failed: {error}",
                502,
            ) from error
    file_rows = connection.execute(
        "SELECT storage_path FROM files WHERE app_id = ?", (app_id,)
    ).fetchall()
    storage_paths = [str(row["storage_path"]) for row in file_rows]
    from .search import delete_app_documents

    connection.execute(
        "UPDATE comments SET parent_id = NULL WHERE app_id = ?", (app_id,)
    )
    connection.execute(
        "DELETE FROM comment_attachments WHERE comment_id IN (SELECT id FROM comments WHERE app_id = ?)",
        (app_id,),
    )
    connection.execute(
        "DELETE FROM comment_mentions WHERE comment_id IN (SELECT id FROM comments WHERE app_id = ?)",
        (app_id,),
    )
    for table in (
        "comments",
        "revisions",
        "trash_entries",
        "notifications",
        "app_visibility",
        "app_settings",
        "app_access_requests",
        "invitations",
        "files",
        "memberships",
    ):
        connection.execute(f"DELETE FROM {table} WHERE app_id = ?", (app_id,))
    connection.execute(
        "DELETE FROM extension_dependencies WHERE owner_kind = 'app' AND owner_key = ?",
        (app_id,),
    )
    delete_app_documents(connection, app_id)
    connection.execute("DELETE FROM apps WHERE id = ?", (app_id,))
    return {
        "app": result_app,
        "storage_paths": storage_paths,
        "ok": True,
    }
