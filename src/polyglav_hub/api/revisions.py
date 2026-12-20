from __future__ import annotations

from flask import Blueprint, Response, request

from ..auth import app_required, client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.revisions import (
    get_revision,
    list_revisions,
    record_revision,
    restore_revision,
)
from ..errors import ApiError
from .responses import success

revisions_api = Blueprint("revisions_api", __name__)


def _target_args() -> tuple[str, str]:
    target_type = str(request.args.get("target_type") or "").strip()
    target_id = str(request.args.get("target_id") or "").strip()
    if not target_type or not target_id:
        raise ApiError(
            "validation_error",
            "target_type and target_id are required",
            422,
            {"field": "target_id"},
        )
    return target_type, target_id


def _pagination() -> tuple[int, int]:
    try:
        limit = int(request.args.get("limit", 50))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        raise ApiError("validation_error", "limit and offset must be integers", 422) from None
    return max(1, min(limit, 200)), max(0, offset)


@revisions_api.get("/api/v1/apps/<app_id>/revisions")
@app_required("content.read")
def index(app_id: str) -> tuple[Response, int]:
    target_type, target_id = _target_args()
    limit, offset = _pagination()
    revisions = list_revisions(
        get_db(), app_id, target_type, target_id, limit=limit, offset=offset
    )
    return success({"revisions": revisions, "limit": limit, "offset": offset})


@revisions_api.post("/api/v1/apps/<app_id>/revisions")
@app_required("content.write")
def create(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    with transaction(connection):
        revision = record_revision(
            connection,
            app_id,
            str(payload.get("target_type") or ""),
            str(payload.get("target_id") or ""),
            payload.get("data"),
            user["id"],
            str(payload.get("reason") or ""),
            kind=str(payload.get("kind") or "minor"),
            label=str(payload.get("label") or ""),
        )
        write_audit(
            connection,
            user["id"],
            "revision.created",
            "revision",
            revision["id"],
            app_id=app_id,
            details={"target_type": revision["target_type"], "target_id": revision["target_id"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"revision": revision}, 201)


@revisions_api.get("/api/v1/apps/<app_id>/revisions/<revision_id>")
@app_required("content.read")
def show(app_id: str, revision_id: str) -> tuple[Response, int]:
    revision = get_revision(get_db(), revision_id)
    if revision is None or revision["app_id"] != app_id:
        raise ApiError("not_found", "Revision not found", 404)
    return success({"revision": revision})


@revisions_api.post("/api/v1/apps/<app_id>/revisions/<revision_id>/restore")
@app_required("content.write")
def restore(app_id: str, revision_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        result = restore_revision(connection, app_id, revision_id, actor_id=user["id"])
        write_audit(
            connection,
            user["id"],
            "revision.restored",
            "revision",
            revision_id,
            app_id=app_id,
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success(result)
