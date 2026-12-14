from __future__ import annotations

from flask import Blueprint, Response, current_app

from ..auth import app_required, client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.portability import export_app_archive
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
