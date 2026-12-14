from __future__ import annotations

from flask import Blueprint, Response, current_app, request

from ..auth import app_required, client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.portability import export_app_archive, import_app_archive
from ..errors import ApiError
from ..auth import login_required
from .responses import success  # noqa: F401 - reserved for archive import response

portability_api = Blueprint("portability_api", __name__)


@portability_api.get("/api/v1/apps/<app_id>/export")
@app_required("app.export")
def export(app_id: str) -> Response:
    user = current_user()
    assert user is not None
    row = get_db().execute("SELECT slug FROM apps WHERE id = ?", (app_id,)).fetchone()
    connection = get_db()
    archive = export_app_archive(
        connection, app_id, data_dir=current_app.config["DATA_DIR"]
    )
    with transaction(connection):
        write_audit(
            connection,
            user["id"],
            "app.exported",
            "app",
            app_id,
            app_id=app_id,
            details={"size_bytes": len(archive)},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    response = Response(archive, mimetype="application/zip")
    response.headers["Content-Disposition"] = (
        f'attachment; filename="app-export-{row["slug"] if row else "app"}.zip"'
    )
    return response


@portability_api.post("/api/v1/apps/import")
@login_required
def import_archive():
    user = current_user()
    assert user is not None
    upload = request.files.get("file")
    if upload is None:
        raise ApiError("validation_error", "Archive file is required", 422, {"field": "file"})
    max_bytes = int(current_app.config.get("MAX_ARCHIVE_BYTES", 50 * 1024 * 1024))
    payload = upload.stream.read(max_bytes + 1)
    connection = get_db()
    with transaction(connection):
        result = import_app_archive(
            connection,
            payload,
            owner_id=user["id"],
            data_dir=current_app.config["DATA_DIR"],
            max_archive_bytes=max_bytes,
        )
        write_audit(
            connection,
            user["id"],
            "app.imported",
            "app",
            result["app"]["id"],
            app_id=result["app"]["id"],
            details={
                "definition_key": result["app"]["definition_key"],
                "files": result["files"],
                "comments": result["comments"],
            },
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success(result, 201)
