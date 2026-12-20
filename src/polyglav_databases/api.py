from __future__ import annotations

import json
import re
from typing import Any

from flask import Blueprint, Response, request

from polyglav_hub.api.responses import success
from polyglav_hub.auth import app_module_required, client_ip, current_user, user_agent
from polyglav_hub.db import get_db, transaction
from polyglav_hub.domain.audit import write_audit
from polyglav_hub.errors import ApiError

from . import queries, references, services

databases_api = Blueprint("databases_api", __name__)


def _body() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Request body must be an object", 422)
    return payload


def _pagination(default_limit: int = 50, maximum: int = 200) -> tuple[int, int]:
    try:
        limit = int(request.args.get("limit", default_limit))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        raise ApiError("validation_error", "limit and offset must be integers", 422) from None
    return max(1, min(limit, maximum)), max(0, offset)


def _json_arg(name: str) -> Any:
    raw = request.args.get(name)
    if raw is None or str(raw).strip() == "":
        return None
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        raise ApiError("validation_error", f"{name} must be valid JSON", 422, {"field": name}) from None
    if not isinstance(value, list):
        raise ApiError("validation_error", f"{name} must be a JSON list", 422, {"field": name})
    return value


def _audit(connection, user_id: str, action: str, entity_id: str, app_id: str, details: dict | None = None) -> None:
    write_audit(
        connection,
        user_id,
        action,
        "database",
        entity_id,
        app_id=app_id,
        details=details or {},
        ip_address=client_ip(),
        user_agent=user_agent(),
    )


@databases_api.get("/api/v1/apps/<app_id>/databases")
@app_module_required("databases", "content.read")
def list_databases(app_id: str) -> tuple[Response, int]:
    return success({"databases": services.list_databases(get_db(), app_id)})


@databases_api.post("/api/v1/apps/<app_id>/databases")
@app_module_required("databases", "content.write")
def create_database(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        database = services.create_database(
            connection,
            app_id,
            user["id"],
            payload.get("title"),
            icon=payload.get("icon", "database"),
            description=payload.get("description", ""),
        )
        _audit(connection, user["id"], "database.created", database["id"], app_id)
    return success({"database": database}, 201)


@databases_api.get("/api/v1/apps/<app_id>/databases/<database_id>")
@app_module_required("databases", "content.read")
def get_database(app_id: str, database_id: str) -> tuple[Response, int]:
    return success(services.database_detail(get_db(), app_id, database_id))


@databases_api.patch("/api/v1/apps/<app_id>/databases/<database_id>")
@app_module_required("databases", "content.write")
def update_database(app_id: str, database_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        database = services.update_database(
            connection,
            app_id,
            database_id,
            title=payload.get("title") if "title" in payload else None,
            icon=payload.get("icon") if "icon" in payload else None,
            description=payload.get("description") if "description" in payload else None,
        )
        _audit(connection, user["id"], "database.updated", database_id, app_id)
    return success({"database": database})


@databases_api.delete("/api/v1/apps/<app_id>/databases/<database_id>")
@app_module_required("databases", "content.write")
def delete_database(app_id: str, database_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    from . import trash

    with transaction(connection):
        entry = trash.delete_database(connection, app_id, database_id, user["id"])
        _audit(connection, user["id"], "database.deleted", database_id, app_id)
    return success({"trash_entry": entry})


@databases_api.get("/api/v1/apps/<app_id>/databases/<database_id>/attributes")
@app_module_required("databases", "content.read")
def list_attributes(app_id: str, database_id: str) -> tuple[Response, int]:
    return success({"attributes": services.list_attributes(get_db(), app_id, database_id)})


@databases_api.post("/api/v1/apps/<app_id>/databases/<database_id>/attributes")
@app_module_required("databases", "content.write")
def create_attribute(app_id: str, database_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        attribute = services.create_attribute(
            connection,
            app_id,
            database_id,
            payload.get("name"),
            payload.get("type"),
            key=payload.get("key"),
            config=payload.get("config"),
            position=payload.get("position"),
        )
        _audit(connection, user["id"], "attribute.created", attribute["id"], app_id, {"database_id": database_id})
    return success({"attribute": attribute}, 201)


@databases_api.patch("/api/v1/apps/<app_id>/databases/<database_id>/attributes/<attribute_id>")
@app_module_required("databases", "content.write")
def update_attribute(app_id: str, database_id: str, attribute_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        attribute = services.update_attribute(
            connection,
            app_id,
            database_id,
            attribute_id,
            name=payload.get("name") if "name" in payload else None,
            attribute_type=payload.get("type") if "type" in payload else None,
            config=payload.get("config") if "config" in payload else None,
            position=payload.get("position") if "position" in payload else None,
        )
        _audit(connection, user["id"], "attribute.updated", attribute_id, app_id, {"database_id": database_id})
    return success({"attribute": attribute})


@databases_api.delete("/api/v1/apps/<app_id>/databases/<database_id>/attributes/<attribute_id>")
@app_module_required("databases", "content.write")
def delete_attribute(app_id: str, database_id: str, attribute_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        attribute = services.delete_attribute(connection, app_id, database_id, attribute_id)
        _audit(connection, user["id"], "attribute.deleted", attribute_id, app_id, {"database_id": database_id})
    return success({"attribute": attribute, "ok": True})


@databases_api.get("/api/v1/apps/<app_id>/databases/<database_id>/views")
@app_module_required("databases", "content.read")
def list_views(app_id: str, database_id: str) -> tuple[Response, int]:
    return success({"views": services.list_views(get_db(), app_id, database_id)})


@databases_api.post("/api/v1/apps/<app_id>/databases/<database_id>/views")
@app_module_required("databases", "content.write")
def create_view(app_id: str, database_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        view = services.create_view(
            connection,
            app_id,
            database_id,
            payload.get("name"),
            payload.get("type"),
            config=payload.get("config"),
            position=payload.get("position"),
        )
        _audit(connection, user["id"], "view.created", view["id"], app_id, {"database_id": database_id})
    return success({"view": view}, 201)


@databases_api.patch("/api/v1/apps/<app_id>/databases/<database_id>/views/<view_id>")
@app_module_required("databases", "content.write")
def update_view(app_id: str, database_id: str, view_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        view = services.update_view(
            connection,
            app_id,
            database_id,
            view_id,
            name=payload.get("name") if "name" in payload else None,
            view_type=payload.get("type") if "type" in payload else None,
            config=payload.get("config") if "config" in payload else None,
            position=payload.get("position") if "position" in payload else None,
        )
        _audit(connection, user["id"], "view.updated", view_id, app_id, {"database_id": database_id})
    return success({"view": view})


@databases_api.delete("/api/v1/apps/<app_id>/databases/<database_id>/views/<view_id>")
@app_module_required("databases", "content.write")
def delete_view(app_id: str, database_id: str, view_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        view = services.delete_view(connection, app_id, database_id, view_id)
        _audit(connection, user["id"], "view.deleted", view_id, app_id, {"database_id": database_id})
    return success({"view": view, "ok": True})


@databases_api.get("/api/v1/apps/<app_id>/databases/<database_id>/records")
@app_module_required("databases", "content.read")
def list_records(app_id: str, database_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    limit, offset = _pagination()
    view_id = str(request.args.get("view_id") or "").strip() or None
    filters = _json_arg("filters")
    sorts = _json_arg("sorts")
    result = queries.query_records(
        get_db(),
        app_id,
        database_id,
        user["id"],
        view_id=view_id,
        filters=filters,
        sorts=sorts,
        limit=limit,
        offset=offset,
    )
    return success(
        {
            "records": result["records"],
            "total": result["total"],
            "limit": limit,
            "offset": offset,
            "view": result["view"],
        }
    )


@databases_api.post("/api/v1/apps/<app_id>/databases/<database_id>/records")
@app_module_required("databases", "content.write")
def create_record(app_id: str, database_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        record = services.create_record(
            connection,
            app_id,
            database_id,
            user["id"],
            payload.get("title"),
            payload.get("values"),
        )
        _audit(connection, user["id"], "record.created", record["id"], app_id, {"database_id": database_id})
    return success({"record": record}, 201)


@databases_api.get("/api/v1/apps/<app_id>/records/<record_id>")
@app_module_required("databases", "content.read")
def get_record(app_id: str, record_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    return success({"record": services.get_record(get_db(), app_id, record_id, user["id"])})


@databases_api.patch("/api/v1/apps/<app_id>/records/<record_id>")
@app_module_required("databases", "content.write")
def update_record(app_id: str, record_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        record = services.update_record(
            connection,
            app_id,
            record_id,
            user["id"],
            title=payload.get("title") if "title" in payload else None,
            values=payload.get("values") if "values" in payload else None,
        )
        _audit(connection, user["id"], "record.updated", record_id, app_id)
    return success({"record": record})


@databases_api.delete("/api/v1/apps/<app_id>/records/<record_id>")
@app_module_required("databases", "content.write")
def delete_record(app_id: str, record_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    from . import trash

    with transaction(connection):
        entry = trash.delete_record(connection, app_id, record_id, user["id"])
        _audit(connection, user["id"], "record.deleted", record_id, app_id)
    return success({"trash_entry": entry})


@databases_api.post("/api/v1/apps/<app_id>/records/<record_id>/snapshot")
@app_module_required("databases", "content.write")
def snapshot_record(app_id: str, record_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    coalesce = payload.get("coalesce", True)
    if not isinstance(coalesce, bool):
        raise ApiError("validation_error", "coalesce must be a boolean", 422)
    connection = get_db()
    from . import revisions

    with transaction(connection):
        revision = revisions.snapshot_record(
            connection,
            app_id,
            record_id,
            user["id"],
            str(payload.get("reason") or "snapshot"),
            coalesce=coalesce,
            kind=str(payload.get("kind") or "minor"),
            label=str(payload.get("label") or ""),
        )
    return success({"revision": revision}, 201)


@databases_api.get("/api/v1/apps/<app_id>/records/<record_id>/history")
@app_module_required("databases", "content.read")
def record_history(app_id: str, record_id: str) -> tuple[Response, int]:
    limit, offset = _pagination()
    from . import revisions

    return success(
        {
            "revisions": revisions.history_records(
                get_db(), app_id, record_id, limit=limit, offset=offset
            ),
            "limit": limit,
            "offset": offset,
        }
    )


@databases_api.get("/api/v1/apps/<app_id>/databases/<database_id>/export.csv")
@app_module_required("databases", "content.read")
def export_csv(app_id: str, database_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    row = services.require_database(connection, app_id, database_id)
    view_id = str(request.args.get("view_id") or "").strip() or None
    filters = _json_arg("filters")
    sorts = _json_arg("sorts")
    text = queries.export_csv(
        connection,
        app_id,
        database_id,
        user["id"],
        view_id=view_id,
        filters=filters,
        sorts=sorts,
    )
    safe_name = re.sub(r"[^a-z0-9]+", "-", str(row["title"]).lower()).strip("-") or "database"
    response = Response(text, mimetype="text/csv")
    response.headers["Content-Disposition"] = f'attachment; filename="{safe_name}.csv"'
    return response


@databases_api.get("/api/v1/apps/<app_id>/databases/page-references")
@app_module_required("databases", "content.read")
def page_reference_options(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    query = str(request.args.get("q") or "")
    limit, _offset = _pagination(50, 100)
    return success(
        {
            "pages": references.list_accessible_pages(
                get_db(), user["id"], query=query, limit=limit
            )
        }
    )
