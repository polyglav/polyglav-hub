from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from ..errors import ApiError
from .apps import require_app
from .clock import new_id, now_iso

_CONTENT_TYPE_RE = re.compile(
    r"^[A-Za-z0-9.+-]+/[A-Za-z0-9.+-]+(?:;\s*[A-Za-z0-9._-]+=[A-Za-z0-9._-]+)?$"
)


def public_file_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "filename": row["filename"],
        "content_type": row["content_type"],
        "size_bytes": int(row["size_bytes"]),
        "sha256": row["sha256"],
        "uploaded_by": row["uploaded_by"],
        "created_at": row["created_at"],
    }


def file_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    data = public_file_dict(row)
    if data is None:
        return None
    data["storage_path"] = row["storage_path"]
    return data


def validate_filename(value: Any) -> str:
    name = str(value or "").strip()
    if (
        not name
        or len(name) > 255
        or name in {".", ".."}
        or any(ord(char) < 32 or ord(char) == 127 for char in name)
        or any(char in name for char in ("/", "\\", '"', ";"))
    ):
        raise ApiError("validation_error", "Filename is invalid", 422, {"field": "filename"})
    return name


def validate_content_type(value: Any) -> str:
    content_type = str(value or "application/octet-stream").strip()
    if (
        not content_type
        or len(content_type) > 120
        or any(ord(char) < 32 or ord(char) == 127 for char in content_type)
        or not _CONTENT_TYPE_RE.fullmatch(content_type)
    ):
        raise ApiError(
            "validation_error",
            "Content type is invalid",
            422,
            {"field": "content_type"},
        )
    return content_type


def resolve_storage_path(data_dir: str | Path, storage_path: str) -> Path:
    root = (Path(data_dir) / "files").resolve()
    target = (root / storage_path).resolve()
    if root not in target.parents:
        raise ApiError("not_found", "File not found", 404)
    return target


def store_file(
    connection: sqlite3.Connection,
    app_id: str,
    uploader_id: str,
    filename: Any,
    content_type: Any,
    data: bytes,
    *,
    data_dir: str | Path,
    max_bytes: int,
) -> dict[str, Any]:
    require_app(connection, app_id)
    clean_name = validate_filename(filename)
    clean_type = validate_content_type(content_type)
    if len(data) > int(max_bytes):
        raise ApiError("payload_too_large", "File exceeds upload size limit", 413)
    if not data:
        raise ApiError("validation_error", "File is empty", 422, {"field": "file"})
    file_id = new_id()
    digest = hashlib.sha256(data).hexdigest()
    relative = f"{app_id}/{file_id}"
    target = resolve_storage_path(data_dir, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{file_id}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, target)
        connection.execute(
            """
            INSERT INTO files
                (id, app_id, filename, content_type, size_bytes, sha256,
                 storage_path, uploaded_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                file_id,
                app_id,
                clean_name,
                clean_type,
                len(data),
                digest,
                relative,
                uploader_id,
                now_iso(),
            ),
        )
    except Exception:
        temporary.unlink(missing_ok=True)
        if target.exists():
            target.unlink(missing_ok=True)
        raise
    return file_dict(get_file(connection, file_id)) or {}


def get_file(connection: sqlite3.Connection, file_id: str) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM files WHERE id = ? AND deleted_at IS NULL", (file_id,)
    ).fetchone()
    return file_dict(row)


def get_public_file(connection: sqlite3.Connection, file_id: str) -> dict[str, Any] | None:
    data = get_file(connection, file_id)
    if data is None:
        return None
    data.pop("storage_path", None)
    return data


def list_files(connection: sqlite3.Connection, app_id: str) -> list[dict[str, Any]]:
    require_app(connection, app_id)
    rows = connection.execute(
        """
        SELECT * FROM files
        WHERE app_id = ? AND deleted_at IS NULL
        ORDER BY created_at DESC, id DESC
        """,
        (app_id,),
    ).fetchall()
    return [public_file_dict(row) or {} for row in rows]


def delete_file(connection: sqlite3.Connection, app_id: str, file_id: str, actor_id: str) -> None:
    record = get_file(connection, file_id)
    if record is None or record["app_id"] != app_id:
        raise ApiError("not_found", "File not found", 404)
    connection.execute(
        "UPDATE files SET deleted_at = ?, deleted_by = ? WHERE id = ?",
        (now_iso(), actor_id, file_id),
    )
