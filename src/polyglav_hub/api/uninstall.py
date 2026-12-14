from __future__ import annotations

from flask import Blueprint, Response, current_app, request

from ..auth import app_required, client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.uninstall import remove_file_blobs, uninstall_app
from ..errors import ApiError
from .responses import success

uninstall_api = Blueprint("uninstall_api", __name__)


@uninstall_api.post("/api/v1/apps/<app_id>/uninstall")
@app_required("app.delete")
def uninstall(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Uninstall payload must be an object", 422)
    archive_confirmed = payload.get("archive_confirmed") is True
    connection = get_db()
    with transaction(connection):
        result = uninstall_app(
            connection,
            app_id,
            user["id"],
            confirm_slug=payload.get("confirm_slug"),
            archive_confirmed=archive_confirmed,
        )
        write_audit(
            connection,
            user["id"],
            "app.uninstalled",
            "app",
            app_id,
            app_id=app_id,
            details={"slug": result["app"]["slug"], "definition_key": result["app"]["definition_key"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    remove_file_blobs(current_app.config["DATA_DIR"], result["storage_paths"])
    return success({"ok": True})
