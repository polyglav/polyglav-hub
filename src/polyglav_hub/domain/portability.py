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
from .clock import new_id, now_iso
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


def active_export_hooks(
    connection: sqlite3.Connection,
    app_id: str,
) -> list[tuple[str, dict[str, Any]]]:
    if not has_app_context():
        return []
    registry = current_app.extensions.get("extensions")
    if registry is None:
        return []
    from ..extensions.dependencies import app_package_keys

    allowed = app_package_keys(connection, app_id)
    hooks: list[tuple[str, dict[str, Any]]] = []
    for item in registry.active_contributions("export_handlers"):
        if str(item.get("package_key") or "") not in allowed:
            continue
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
               revisions.kind, revisions.label,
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
    for hook_key, handler in active_export_hooks(connection, app_id):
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
        "visibility": [
            {"email": item["email"], "visible": bool(item["visible"])}
            for item in visibility
        ],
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


def _remap_value(value: Any, flat: dict[str, str]) -> Any:
    if isinstance(value, str):
        return flat.get(value, value)
    if isinstance(value, list):
        return [_remap_value(item, flat) for item in value]
    if isinstance(value, dict):
        return {key: _remap_value(item, flat) for key, item in value.items()}
    return value


def _remap_reference(
    kind: str,
    value: str,
    maps: dict[str, dict[str, str]],
    flat: dict[str, str],
) -> str:
    selected = maps.get(kind)
    if selected is not None and value in selected:
        return selected[value]
    return flat.get(value, value)


def _validated_archive_entries(
    archive_bytes: bytes,
    *,
    max_archive_bytes: int,
    max_uncompressed_bytes: int,
    max_entries: int,
    max_file_bytes: int,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, tuple[dict[str, Any], bytes]]]:
    if not archive_bytes or len(archive_bytes) > max_archive_bytes:
        raise ApiError("payload_too_large", "Archive exceeds size limit", 413)
    try:
        bundle = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except zipfile.BadZipFile:
        raise ApiError("validation_error", "Invalid archive file", 422) from None
    with bundle:
        infos = bundle.infolist()
        if len(infos) > max_entries:
            raise ApiError("validation_error", "Archive contains too many entries", 422)
        names: set[str] = set()
        total = 0
        for info in infos:
            name = info.filename
            if (
                not name
                or name.startswith("/")
                or "\\" in name
                or "\x00" in name
                or ".." in Path(name).parts
                or name in names
            ):
                raise ApiError("validation_error", "Archive contains an unsafe path", 422)
            if info.file_size > max_file_bytes:
                raise ApiError("payload_too_large", "Archive entry exceeds size limit", 413)
            names.add(name)
            total += info.file_size
        if total > max_uncompressed_bytes:
            raise ApiError("payload_too_large", "Archive expands beyond size limits", 413)
        if "manifest.json" not in names or "data.json" not in names:
            raise ApiError("validation_error", "Archive is missing manifest or data", 422)
        try:
            manifest = json.loads(bundle.read("manifest.json").decode("utf-8"))
            data = json.loads(bundle.read("data.json").decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise ApiError("validation_error", "Archive metadata is invalid", 422) from None
        if not isinstance(manifest, dict) or manifest.get("format") != ARCHIVE_FORMAT:
            raise ApiError("validation_error", "Unsupported archive format", 422)
        if not isinstance(data, dict) or not isinstance(data.get("app"), dict):
            raise ApiError("validation_error", "Archive app data is invalid", 422)
        allowed_entries = {"manifest.json", "data.json"}
        files: dict[str, tuple[dict[str, Any], bytes]] = {}
        raw_files = data.get("files") or []
        if not isinstance(raw_files, list):
            raise ApiError("validation_error", "Archive file metadata is invalid", 422)
        from .files import validate_content_type, validate_filename

        for item in raw_files:
            if not isinstance(item, dict):
                raise ApiError("validation_error", "Archive file metadata is invalid", 422)
            old_id = str(item.get("id") or "").strip()
            if not old_id or old_id in files:
                raise ApiError("validation_error", "Archive file id is invalid", 422)
            filename = validate_filename(item.get("filename"))
            content_type = validate_content_type(item.get("content_type"))
            member = f"files/{old_id}"
            if member not in names:
                raise ApiError("validation_error", "Archive file payload is missing", 422)
            content = bundle.read(member)
            digest = hashlib.sha256(content).hexdigest()
            if (
                str(item.get("sha256") or "") != digest
                or int(item.get("size_bytes") or -1) != len(content)
                or len(content) > max_file_bytes
            ):
                raise ApiError("validation_error", "Archive file checksum mismatch", 422)
            allowed_entries.add(member)
            files[old_id] = (
                {
                    **item,
                    "id": old_id,
                    "filename": filename,
                    "content_type": content_type,
                    "sha256": digest,
                    "size_bytes": len(content),
                },
                content,
            )
        if names != allowed_entries:
            raise ApiError("validation_error", "Archive contains unexpected entries", 422)
    return manifest, data, files


def import_app_archive(
    connection: sqlite3.Connection,
    archive_bytes: bytes,
    *,
    owner_id: str,
    data_dir: str | Path,
    max_archive_bytes: int = 50 * 1024 * 1024,
    max_uncompressed_bytes: int = 200 * 1024 * 1024,
    max_entries: int = 1002,
    max_file_bytes: int = 50 * 1024 * 1024,
) -> dict[str, Any]:
    from ..extensions.catalog import get_app_definition
    from ..extensions.dependencies import definition_diagnostics
    from .app_settings import set_app_settings
    from .apps import (
        get_app,
        get_app_by_definition,
        install_from_catalog,
        update_app,
    )
    from .comments import _body
    from .search import reindex_app
    from .users import get_user_by_email, require_user

    require_user(connection, owner_id)
    manifest, data, files = _validated_archive_entries(
        archive_bytes,
        max_archive_bytes=max_archive_bytes,
        max_uncompressed_bytes=max_uncompressed_bytes,
        max_entries=max_entries,
        max_file_bytes=max_file_bytes,
    )
    app_info = data["app"]
    definition_key = str(
        manifest.get("definition_key") or app_info.get("definition_key") or ""
    ).strip()
    definition_version = str(
        manifest.get("definition_version") or app_info.get("definition_version") or ""
    ).strip()
    if not definition_key:
        raise ApiError("validation_error", "Archive app definition key is missing", 422)
    definition = get_app_definition(connection, definition_key)
    if definition is None:
        raise ApiError(
            "conflict",
            "The archive app definition is not installed",
            409,
            {"field": "definition_key", "definition_key": definition_key},
        )
    if str(definition["version"]) != definition_version:
        raise ApiError(
            "conflict",
            "Archive definition version does not match the installed definition",
            409,
            {
                "field": "definition_version",
                "definition_version": definition_version,
                "available": definition["version"],
            },
        )
    if (
        app_info.get("definition_key")
        and str(app_info["definition_key"]) != definition_key
    ) or (
        app_info.get("definition_version")
        and str(app_info["definition_version"]) != definition_version
    ):
        raise ApiError("validation_error", "Archive definition metadata is inconsistent", 422)
    if get_app_by_definition(connection, definition_key) is not None:
        raise ApiError(
            "conflict",
            "This app definition is already installed",
            409,
            {"field": "definition_key"},
        )
    diagnostics = definition_diagnostics(connection, definition)
    if diagnostics:
        raise ApiError(
            "conflict",
            "The app definition cannot be installed",
            409,
            {"diagnostics": diagnostics},
        )
    settings_payload: dict[str, Any] = {}
    raw_settings = data.get("settings") or []
    if not isinstance(raw_settings, list):
        raise ApiError("validation_error", "Archive settings are invalid", 422)
    for item in raw_settings:
        if not isinstance(item, dict) or not item.get("key"):
            raise ApiError("validation_error", "Archive setting is invalid", 422)
        key = str(item["key"])
        if key in settings_payload:
            raise ApiError("validation_error", "Archive setting is duplicated", 422)
        settings_payload[key] = item.get("value")
    memberships = data.get("memberships") or []
    access_requests = data.get("access_requests") or []
    visibility = data.get("visibility") or []
    comments = data.get("comments") or []
    revisions = data.get("revisions") or []
    extensions = data.get("extensions") or {}
    if not all(
        isinstance(item, list)
        for item in (memberships, access_requests, visibility, comments, revisions)
    ) or not isinstance(extensions, dict):
        raise ApiError("validation_error", "Archive sections are invalid", 422)
    for item in comments:
        if not isinstance(item, dict):
            raise ApiError("validation_error", "Archive comment is invalid", 422)
        _body(item.get("body"))
        if str(item.get("parent_id") or "") and str(item["parent_id"]) not in {
            str(entry.get("id")) for entry in comments if isinstance(entry, dict)
        }:
            raise ApiError("validation_error", "Archive comment parent is invalid", 422)
        for old_file in item.get("attachment_ids") or []:
            if str(old_file) not in files:
                raise ApiError("validation_error", "Archive comment attachment is missing", 422)
    for item in revisions:
        if not isinstance(item, dict):
            raise ApiError("validation_error", "Archive revision is invalid", 422)
        try:
            json.dumps(item.get("data"))
        except (TypeError, ValueError):
            raise ApiError("validation_error", "Archive revision data is invalid", 422) from None

    written_paths: list[Path] = []
    original_files: list[Path] = []
    try:
        new_app = install_from_catalog(connection, owner_id, definition_key)
        new_app_id = new_app["id"]
        archive_description = str(app_info.get("description") or "")
        archive_policy = str(app_info.get("join_policy") or "invite_only")
        if archive_description != new_app["description"] or archive_policy != new_app["join_policy"]:
            update_app(
                connection,
                new_app_id,
                description=archive_description,
                join_policy=archive_policy,
                actor_id=owner_id,
            )
        if settings_payload:
            set_app_settings(connection, new_app_id, settings_payload, actor_id=owner_id)

        file_maps: dict[str, str] = {}
        file_written: list[tuple[str, dict[str, Any], bytes]] = []
        for old_file_id, (metadata, content) in files.items():
            new_file_id = new_id()
            relative = f"{new_app_id}/{new_file_id}"
            target = resolve_storage_path(data_dir, relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f".{new_file_id}.tmp")
            temporary.write_bytes(content)
            import os

            os.replace(temporary, target)
            written_paths.append(target)
            uploader = get_user_by_email(
                connection, str(metadata.get("uploaded_by_email") or "")
            )
            connection.execute(
                """
                INSERT INTO files
                    (id, app_id, filename, content_type, size_bytes, sha256,
                     storage_path, uploaded_by, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_file_id,
                    new_app_id,
                    metadata["filename"],
                    metadata["content_type"],
                    metadata["size_bytes"],
                    metadata["sha256"],
                    relative,
                    uploader["id"] if uploader else owner_id,
                    str(metadata.get("created_at") or now_iso()),
                ),
            )
            file_maps[old_file_id] = new_file_id
            file_written.append((old_file_id, metadata, content))
        original_files = list(written_paths)

        maps: dict[str, dict[str, str]] = {"files": file_maps}
        flat: dict[str, str] = dict(file_maps)
        active_hooks = {key: handler for key, handler in active_export_hooks(connection, new_app_id)}
        for hook_key, payload in extensions.items():
            handler = active_hooks.get(str(hook_key))
            if handler is None or not callable(handler.get("import_")):
                raise ApiError(
                    "conflict",
                    f"No active import handler for extension data: {hook_key}",
                    409,
                    {"field": "extensions", "key": hook_key},
                )
            try:
                result = handler["import_"](
                    connection,
                    new_app_id,
                    payload,
                    dict(file_maps),
                )
            except ApiError:
                raise
            except Exception as error:  # noqa: BLE001 - hook failures abort import
                raise ApiError(
                    "upstream_error",
                    f"Import hook {hook_key} failed: {error}",
                    502,
                ) from error
            if result is None:
                continue
            if not isinstance(result, dict):
                raise ApiError("validation_error", "Import hook returned invalid id map", 422)
            if all(isinstance(value, str) for value in result.values()):
                result = {str(hook_key): result}
            for kind, mapping in result.items():
                if not isinstance(mapping, dict):
                    raise ApiError("validation_error", "Import hook returned invalid id map", 422)
                normalized = {str(old): str(new) for old, new in mapping.items()}
                maps.setdefault(str(kind), {}).update(normalized)
                flat.update(normalized)

        owner_email = connection.execute(
            "SELECT email FROM users WHERE id = ?", (owner_id,)
        ).fetchone()["email"]
        unresolved: list[str] = []
        for item in memberships:
            if not isinstance(item, dict):
                raise ApiError("validation_error", "Archive membership is invalid", 422)
            email = str(item.get("email") or "").strip().lower()
            role = str(item.get("role") or "member")
            if role not in {"owner", "admin", "member", "guest"}:
                raise ApiError("validation_error", "Archive membership role is invalid", 422)
            if email == owner_email:
                continue
            user = get_user_by_email(connection, email)
            if user is None:
                unresolved.append(email)
                continue
            connection.execute(
                """
                INSERT INTO memberships (app_id, user_id, role, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(app_id, user_id) DO UPDATE SET role = excluded.role
                """,
                (
                    new_app_id,
                    user["id"],
                    role,
                    str(item.get("created_at") or now_iso()),
                    now_iso(),
                ),
            )
        for item in access_requests:
            if not isinstance(item, dict):
                raise ApiError("validation_error", "Archive access request is invalid", 422)
            status = str(item.get("status") or "pending")
            if status not in {"pending", "approved", "denied", "cancelled"}:
                raise ApiError("validation_error", "Archive access request status is invalid", 422)
            user = get_user_by_email(connection, str(item.get("requester_email") or ""))
            if user is None:
                if str(item.get("requester_email") or ""):
                    unresolved.append(str(item.get("requester_email")))
                continue
            if connection.execute(
                "SELECT 1 FROM memberships WHERE app_id = ? AND user_id = ?",
                (new_app_id, user["id"]),
            ).fetchone():
                continue
            if status == "pending" and connection.execute(
                "SELECT 1 FROM app_access_requests WHERE app_id = ? AND user_id = ? AND status = 'pending'",
                (new_app_id, user["id"]),
            ).fetchone():
                continue
            decider = get_user_by_email(connection, str(item.get("decided_by_email") or ""))
            connection.execute(
                """
                INSERT INTO app_access_requests
                    (id, app_id, user_id, message, status, created_at, decided_at, decided_by)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id(),
                    new_app_id,
                    user["id"],
                    str(item.get("message") or ""),
                    status,
                    str(item.get("created_at") or now_iso()),
                    item.get("decided_at"),
                    decider["id"] if decider else None,
                ),
            )
        for item in visibility:
            if not isinstance(item, dict):
                raise ApiError("validation_error", "Archive visibility entry is invalid", 422)
            user = get_user_by_email(connection, str(item.get("email") or ""))
            if user is None:
                continue
            visible = item.get("visible")
            if not isinstance(visible, bool):
                raise ApiError("validation_error", "Archive visibility value is invalid", 422)
            connection.execute(
                """
                INSERT INTO app_visibility (app_id, user_id, visible, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(app_id, user_id) DO UPDATE SET visible = excluded.visible
                """,
                (new_app_id, user["id"], 1 if visible else 0, now_iso()),
            )
        comment_maps: dict[str, str] = {}
        for item in comments:
            old_id = str(item.get("id") or "")
            if not old_id:
                raise ApiError("validation_error", "Archive comment id is missing", 422)
            comment_maps[old_id] = new_id()
        maps["comments"] = comment_maps
        flat.update(comment_maps)
        revision_maps: dict[str, str] = {}
        for item in revisions:
            old_id = str(item.get("id") or "")
            if not old_id:
                raise ApiError("validation_error", "Archive revision id is missing", 422)
            revision_maps[old_id] = new_id()
        maps["revisions"] = revision_maps
        flat.update(revision_maps)
        for item in comments:
            old_id = str(item["id"])
            new_comment_id = comment_maps[old_id]
            author = get_user_by_email(connection, str(item.get("author_email") or ""))
            if author is None:
                unresolved.append(str(item.get("author_email") or ""))
                continue
            parent_old = str(item.get("parent_id") or "")
            parent_new = comment_maps.get(parent_old) if parent_old else None
            target_type = str(item.get("target_type") or "")
            target_id = _remap_reference(
                target_type,
                str(item.get("target_id") or ""),
                maps,
                flat,
            )
            anchor = _remap_value(item.get("anchor") or {}, flat)
            connection.execute(
                """
                INSERT INTO comments
                    (id, app_id, target_type, target_id, anchor_json, parent_id,
                     author_id, body, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_comment_id,
                    new_app_id,
                    target_type,
                    target_id,
                    json.dumps(anchor, sort_keys=True),
                    parent_new,
                    author["id"],
                    str(item.get("body") or ""),
                    "resolved" if item.get("status") == "resolved" else "open",
                    str(item.get("created_at") or now_iso()),
                    str(item.get("updated_at") or now_iso()),
                ),
            )
            for old_file_id in item.get("attachment_ids") or []:
                connection.execute(
                    """
                    INSERT OR IGNORE INTO comment_attachments
                        (comment_id, file_id, attached_by, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        new_comment_id,
                        file_maps[str(old_file_id)],
                        author["id"],
                        now_iso(),
                    ),
                )
            for email in item.get("mention_emails") or []:
                mentioned = get_user_by_email(connection, str(email))
                if mentioned is None:
                    if email:
                        unresolved.append(str(email))
                    continue
                connection.execute(
                    "INSERT OR IGNORE INTO comment_mentions (comment_id, user_id) VALUES (?, ?)",
                    (new_comment_id, mentioned["id"]),
                )
        for item in revisions:
            new_revision_id = revision_maps[str(item["id"])]
            actor = get_user_by_email(connection, str(item.get("actor_email") or ""))
            target_type = str(item.get("target_type") or "")
            target_id = _remap_reference(
                target_type,
                str(item.get("target_id") or ""),
                maps,
                flat,
            )
            revision_data = _remap_value(item.get("data"), flat)
            connection.execute(
                """
                INSERT INTO revisions
                    (id, app_id, target_type, target_id, revision_number, data_json,
                     actor_id, reason, kind, label, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_revision_id,
                    new_app_id,
                    target_type,
                    target_id,
                    int(item.get("revision_number") or 1),
                    json.dumps(revision_data, sort_keys=True),
                    actor["id"] if actor else None,
                    str(item.get("reason") or ""),
                    str(item.get("kind") or "minor"),
                    str(item.get("label") or ""),
                    str(item.get("created_at") or now_iso()),
                ),
            )
        reindex_app(connection, new_app_id)
        row = get_app(connection, new_app_id)
        result = {
            "app": {
                "id": row["id"],
                "name": row["name"],
                "slug": row["slug"],
                "description": row["description"],
                "join_policy": row["join_policy"],
                "definition_key": row["definition_key"],
                "definition_version": row["definition_version"],
            },
            "files": len(files),
            "comments": len(comments),
            "revisions": len(revisions),
            "memberships": len(memberships),
            "access_requests": len(access_requests),
            "unresolved_users": sorted(set(unresolved)),
        }
        return result
    except Exception:
        for path in written_paths:
            path.unlink(missing_ok=True)
        raise
