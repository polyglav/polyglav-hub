from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from flask import Blueprint, Response, current_app, request

from ..auth import app_required, client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.files import (
    delete_file,
    get_file,
    list_files,
    resolve_storage_path,
    store_file,
)
from ..errors import ApiError
from .responses import success

files_api = Blueprint("files_api", __name__)


@files_api.get("/api/v1/apps/<app_id>/files")
@app_required("content.read")
def index(app_id: str) -> tuple[Response, int]:
    return success({"files": list_files(get_db(), app_id)})


@files_api.post("/api/v1/apps/<app_id>/files")
@app_required("content.write")
def upload(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    upload_file = request.files.get("file")
    if upload_file is None:
        raise ApiError("validation_error", "File is required", 422, {"field": "file"})
    max_bytes = int(current_app.config["MAX_UPLOAD_BYTES"])
    payload = upload_file.stream.read(max_bytes + 1)
    connection = get_db()
    with transaction(connection):
        record = store_file(
            connection,
            app_id,
            user["id"],
            upload_file.filename,
            upload_file.mimetype,
            payload,
            data_dir=current_app.config["DATA_DIR"],
            max_bytes=max_bytes,
        )
        write_audit(
            connection,
            user["id"],
            "file.uploaded",
            "file",
            record["id"],
            app_id=app_id,
            details={"filename": record["filename"], "size": record["size_bytes"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    record.pop("storage_path", None)
    return success({"file": record}, 201)


@files_api.get("/api/v1/apps/<app_id>/files/<file_id>")
@app_required("content.read")
def download(app_id: str, file_id: str) -> Response:
    connection = get_db()
    record = get_file(connection, file_id)
    if record is None or record["app_id"] != app_id:
        raise ApiError("not_found", "File not found", 404)
    path = resolve_storage_path(current_app.config["DATA_DIR"], record["storage_path"])
    if not path.is_file():
        raise ApiError("not_found", "File not found", 404)
    response = Response(path.read_bytes(), mimetype=record["content_type"])
    fallback = "download"
    response.headers["Content-Disposition"] = (
        f'attachment; filename="{fallback}"; '
        f"filename*=UTF-8''{quote(record['filename'], safe='')}"
    )
    return response


@files_api.delete("/api/v1/apps/<app_id>/files/<file_id>")
@app_required("content.write")
def delete(app_id: str, file_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        delete_file(connection, app_id, file_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "file.deleted",
            "file",
            file_id,
            app_id=app_id,
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"ok": True})
