from __future__ import annotations

from typing import Any

from polyglav_hub.db import transaction
from polyglav_hub.domain.permissions import app_access
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.dependencies import app_declares_module

from . import queries, services


def _context(context: Any, permission: str) -> tuple[str, str, Any]:
    if not isinstance(context, dict):
        raise ApiError("validation_error", "Tool context is required", 422)
    app_id = str(context.get("app_id") or "")
    user_id = str(context.get("user_id") or "")
    connection = context.get("connection")
    if not app_id or not user_id or connection is None:
        raise ApiError("validation_error", "Trusted app and user context are required", 422)
    app_access(connection, app_id, user_id, permission)
    if not app_declares_module(connection, app_id, "databases"):
        raise ApiError("not_found", "Module is not available for this app", 404)
    return app_id, user_id, connection


def _args(arguments: Any) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise ApiError("validation_error", "Tool arguments must be an object", 422)
    return arguments


def _list(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, _user_id, connection = _context(context, "content.read")
    args = _args(arguments)
    needle = str(args.get("query") or "").strip().lower()[:100]
    databases = [
        {
            "id": item["id"],
            "title": item["title"],
            "icon": item["icon"],
            "description": item["description"],
            "record_count": item.get("record_count", 0),
        }
        for item in services.list_databases(connection, app_id)
        if not needle
        or needle in str(item["title"]).lower()
        or needle in str(item["description"]).lower()
    ]
    return {"databases": databases[:50]}


def _schema(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, _user_id, connection = _context(context, "content.read")
    args = _args(arguments)
    database_id = str(args.get("database_id") or "")
    return services.database_detail(connection, app_id, database_id)


def _query(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, user_id, connection = _context(context, "content.read")
    args = _args(arguments)
    database_id = str(args.get("database_id") or "")
    view_id = str(args.get("view_id") or "").strip() or None
    try:
        limit = max(1, min(int(args.get("limit", 25)), 50))
        offset = max(0, int(args.get("offset", 0)))
    except (TypeError, ValueError):
        raise ApiError("validation_error", "limit and offset must be integers", 422) from None
    filters = args.get("filters")
    sorts = args.get("sorts")
    if filters is not None and not isinstance(filters, list):
        raise ApiError("validation_error", "filters must be a list", 422)
    if sorts is not None and not isinstance(sorts, list):
        raise ApiError("validation_error", "sorts must be a list", 422)
    result = queries.query_records(
        connection,
        app_id,
        database_id,
        user_id,
        view_id=view_id,
        filters=filters,
        sorts=sorts,
        limit=limit,
        offset=offset,
    )
    return result


def _get_record(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, user_id, connection = _context(context, "content.read")
    args = _args(arguments)
    record_id = str(args.get("record_id") or "")
    return {"record": services.get_record(connection, app_id, record_id, user_id)}


def _create_record(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, user_id, connection = _context(context, "content.write")
    args = _args(arguments)
    database_id = str(args.get("database_id") or "")
    values = args.get("values")
    if values is not None and not isinstance(values, dict):
        raise ApiError("validation_error", "values must be an object", 422)
    with transaction(connection):
        record = services.create_record(
            connection,
            app_id,
            database_id,
            user_id,
            args.get("title"),
            values or {},
        )
    return {"record": record}


def _update_record(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, user_id, connection = _context(context, "content.write")
    args = _args(arguments)
    record_id = str(args.get("record_id") or "")
    values = args.get("values")
    if values is not None and not isinstance(values, dict):
        raise ApiError("validation_error", "values must be an object", 422)
    allowed = {"record_id", "title", "values"}
    unexpected = sorted(key for key in args if key not in allowed)
    if unexpected:
        raise ApiError("validation_error", "Unsupported tool arguments", 422, {"fields": unexpected})
    with transaction(connection):
        record = services.update_record(
            connection,
            app_id,
            record_id,
            user_id,
            title=args.get("title") if "title" in args else None,
            values=values if "values" in args else None,
        )
    return {"record": record}


def database_tools() -> list[dict[str, Any]]:
    return [
        {
            "key": "databases.list",
            "name": "List databases",
            "description": "List databases in the current app.",
            "parameters": {"query": "string"},
            "handler": _list,
        },
        {
            "key": "databases.schema",
            "name": "Read database schema",
            "description": "Read a database with its attributes and views.",
            "parameters": {"database_id": "string"},
            "handler": _schema,
        },
        {
            "key": "databases.query",
            "name": "Query database records",
            "description": "Query records using a saved view or explicit filters and sorts.",
            "parameters": {
                "database_id": "string",
                "view_id": "string",
                "filters": "array",
                "sorts": "array",
                "limit": "integer",
                "offset": "integer",
            },
            "handler": _query,
        },
        {
            "key": "databases.get_record",
            "name": "Read database record",
            "description": "Read a record and resolved field values.",
            "parameters": {"record_id": "string"},
            "handler": _get_record,
        },
        {
            "key": "databases.create_record",
            "name": "Create database record",
            "description": "Create a validated record in a database.",
            "parameters": {"database_id": "string", "title": "string", "values": "object"},
            "handler": _create_record,
        },
        {
            "key": "databases.update_record",
            "name": "Update database record",
            "description": "Update a record title or values using typed validation.",
            "parameters": {"record_id": "string", "title": "string", "values": "object"},
            "handler": _update_record,
        },
    ]
