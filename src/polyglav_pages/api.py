from __future__ import annotations

from flask import Blueprint, Response, request

from polyglav_hub.api.responses import success
from polyglav_hub.auth import app_module_required, client_ip, current_user, user_agent
from polyglav_hub.db import get_db, transaction
from polyglav_hub.domain.audit import write_audit
from polyglav_hub.errors import ApiError

from . import services
from .links import backlinks as list_backlinks
from .revisions import history as page_history, snapshot_page
from .trash import delete_page

pages_api = Blueprint("pages_api", __name__)


def _body() -> dict:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Request body must be an object", 422)
    return payload


@pages_api.get("/api/v1/apps/<app_id>/pages")
@app_module_required("pages", "content.read")
def index(app_id: str) -> tuple[Response, int]:
    connection = get_db()
    pages = services.list_pages(connection, app_id)
    return success({"pages": pages})


@pages_api.post("/api/v1/apps/<app_id>/pages")
@app_module_required("pages", "content.write")
def create(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        page = services.create_page(
            connection,
            app_id,
            user["id"],
            payload.get("title"),
            parent_id=payload.get("parent_id"),
            kind=payload.get("kind") or "document",
            metadata=payload.get("metadata"),
            icon=payload.get("icon") or "note",
        )
        write_audit(
            connection,
            user["id"],
            "page.created",
            "page",
            page["id"],
            app_id=app_id,
            details={"kind": page["kind"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"page": page}, 201)


@pages_api.get("/api/v1/apps/<app_id>/pages/<page_id>")
@app_module_required("pages", "content.read")
def show(app_id: str, page_id: str) -> tuple[Response, int]:
    row = services.require_page(get_db(), app_id, page_id)
    return success({"page": services.page_dict(row)})


@pages_api.patch("/api/v1/apps/<app_id>/pages/<page_id>")
@app_module_required("pages", "content.write")
def update(app_id: str, page_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    allowed = {"title", "icon", "kind", "metadata", "parent_id"}
    unexpected = sorted(key for key in payload if key not in allowed)
    if unexpected:
        raise ApiError(
            "validation_error",
            "Unsupported page fields",
            422,
            {"fields": unexpected},
        )
    with transaction(connection):
        page = services.update_page(
            connection,
            app_id,
            page_id,
            title=payload.get("title") if "title" in payload else None,
            icon=payload.get("icon") if "icon" in payload else None,
            kind=payload.get("kind") if "kind" in payload else None,
            metadata=payload.get("metadata") if "metadata" in payload else None,
            parent_id=payload.get("parent_id") if "parent_id" in payload else ...,
        )
        write_audit(
            connection,
            user["id"],
            "page.updated",
            "page",
            page_id,
            app_id=app_id,
            details={"fields": sorted(payload)},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"page": page})


@pages_api.delete("/api/v1/apps/<app_id>/pages/<page_id>")
@app_module_required("pages", "content.write")
def delete(app_id: str, page_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        entry = delete_page(connection, app_id, page_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "page.deleted",
            "page",
            page_id,
            app_id=app_id,
            details={"trash_entry_id": entry["id"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"trash_entry": entry})


@pages_api.post("/api/v1/apps/<app_id>/pages/<page_id>/move")
@app_module_required("pages", "content.write")
def move(app_id: str, page_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    parent_id = payload.get("parent_id")
    if parent_id is not None and not isinstance(parent_id, str):
        raise ApiError("validation_error", "parent_id must be a string or null", 422)
    position = payload.get("position")
    if position is not None and (isinstance(position, bool) or not isinstance(position, int)):
        raise ApiError("validation_error", "position must be an integer", 422)
    connection = get_db()
    with transaction(connection):
        page = services.move_page(connection, app_id, page_id, parent_id, position)
        write_audit(
            connection,
            user["id"],
            "page.moved",
            "page",
            page_id,
            app_id=app_id,
            details={"parent_id": parent_id, "position": page["position"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"page": page})


@pages_api.get("/api/v1/apps/<app_id>/pages/<page_id>/backlinks")
@app_module_required("pages", "content.read")
def backlinks(app_id: str, page_id: str) -> tuple[Response, int]:
    return success({"backlinks": list_backlinks(get_db(), app_id, page_id)})


@pages_api.post("/api/v1/apps/<app_id>/pages/reorder")
@app_module_required("pages", "content.write")
def reorder(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    parent_id = payload.get("parent_id")
    if parent_id is not None and not isinstance(parent_id, str):
        raise ApiError("validation_error", "parent_id must be a string or null", 422)
    connection = get_db()
    with transaction(connection):
        pages = services.reorder_pages(connection, app_id, parent_id, payload.get("page_ids"))
        write_audit(
            connection,
            user["id"],
            "pages.reordered",
            "page",
            parent_id or app_id,
            app_id=app_id,
            details={"count": len(pages)},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"pages": pages})


@pages_api.get("/api/v1/apps/<app_id>/pages/<page_id>/history")
@app_module_required("pages", "content.read")
def history(app_id: str, page_id: str) -> tuple[Response, int]:
    try:
        limit = int(request.args.get("limit", 50))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        raise ApiError("validation_error", "limit and offset must be integers", 422) from None
    limit = max(1, min(limit, 200))
    offset = max(0, offset)
    revisions = page_history(get_db(), app_id, page_id, limit=limit, offset=offset)
    return success({"revisions": revisions, "limit": limit, "offset": offset})


@pages_api.post("/api/v1/apps/<app_id>/pages/<page_id>/snapshot")
@app_module_required("pages", "content.write")
def snapshot(app_id: str, page_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Request body must be an object", 422)
    coalesce = payload.get("coalesce", True)
    if not isinstance(coalesce, bool):
        raise ApiError("validation_error", "coalesce must be a boolean", 422)
    reason = str(payload.get("reason") or "autosave")
    connection = get_db()
    with transaction(connection):
        revision = snapshot_page(
            connection,
            app_id,
            page_id,
            user["id"],
            reason,
            coalesce=coalesce,
            kind=str(payload.get("kind") or "minor"),
            label=str(payload.get("label") or ""),
        )
    return success({"revision": revision}, 201)


@pages_api.get("/api/v1/apps/<app_id>/page-kinds")
@app_module_required("pages", "content.read")
def list_kinds(app_id: str) -> tuple[Response, int]:
    return success({"page_kinds": services.list_kinds(get_db(), app_id)})


@pages_api.post("/api/v1/apps/<app_id>/page-kinds")
@app_module_required("pages", "app.settings.manage")
def create_kind(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        kind = services.create_kind(
            connection,
            app_id,
            payload.get("key"),
            payload.get("name"),
            payload.get("schema"),
        )
        write_audit(
            connection,
            user["id"],
            "page_kind.created",
            "page_kind",
            kind["id"],
            app_id=app_id,
            details={"key": kind["key"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"page_kind": kind}, 201)


@pages_api.patch("/api/v1/apps/<app_id>/page-kinds/<kind_key>")
@app_module_required("pages", "app.settings.manage")
def update_kind(app_id: str, kind_key: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        kind = services.update_kind(
            connection,
            app_id,
            kind_key,
            name=payload.get("name") if "name" in payload else None,
            schema=payload.get("schema") if "schema" in payload else None,
        )
        write_audit(
            connection,
            user["id"],
            "page_kind.updated",
            "page_kind",
            kind["id"],
            app_id=app_id,
            details={"key": kind["key"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"page_kind": kind})
