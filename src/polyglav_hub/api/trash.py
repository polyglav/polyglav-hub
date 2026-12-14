from __future__ import annotations

from flask import Blueprint, Response, request

from ..auth import app_required, client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.trash import list_trash, purge_trash, restore_trash
from ..errors import ApiError
from .responses import success

trash_api = Blueprint("trash_api", __name__)


def _pagination() -> tuple[int, int]:
    try:
        limit = int(request.args.get("limit", 100))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        raise ApiError("validation_error", "limit and offset must be integers", 422) from None
    return max(1, min(limit, 200)), max(0, offset)


@trash_api.get("/api/v1/apps/<app_id>/trash")
@app_required("app.read")
def index(app_id: str) -> tuple[Response, int]:
    limit, offset = _pagination()
    entries = list_trash(get_db(), app_id, limit=limit, offset=offset)
    return success({"entries": entries, "limit": limit, "offset": offset})


@trash_api.post("/api/v1/apps/<app_id>/trash/<entry_id>/restore")
@app_required("app.settings.manage")
def restore(app_id: str, entry_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        entry = restore_trash(connection, app_id, entry_id)
        write_audit(
            connection,
            user["id"],
            "trash.restored",
            "trash",
            entry_id,
            app_id=app_id,
            details={"entity_type": entry["entity_type"], "entity_id": entry["entity_id"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"entry": entry})


@trash_api.delete("/api/v1/apps/<app_id>/trash/<entry_id>")
@app_required("app.settings.manage")
def purge(app_id: str, entry_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        entry = purge_trash(connection, app_id, entry_id)
        write_audit(
            connection,
            user["id"],
            "trash.purged",
            "trash",
            entry_id,
            app_id=app_id,
            details={"entity_type": entry["entity_type"], "entity_id": entry["entity_id"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"entry": entry})
