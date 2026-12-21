from __future__ import annotations

import sqlite3
from typing import Any

from flask import current_app, has_app_context

from polyglav_hub.domain.permissions import app_access
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.dependencies import app_package_keys


def _registry():
    if not has_app_context():
        return None
    return current_app.extensions.get("extensions")


def _active_tool_entries(connection: sqlite3.Connection, registry) -> list[dict[str, Any]]:
    if registry is None:
        return []
    return registry.active_contributions("tools")


def _context_for(
    connection: sqlite3.Connection,
    user_id: str,
    app_id: str,
    scope: str,
    request_id: str | None = None,
) -> dict[str, Any]:
    app_access(connection, app_id, user_id, "app.read")
    return {
        "connection": connection,
        "app_id": app_id,
        "user_id": user_id,
        "scope": scope,
        "request_id": request_id or "",
    }


def allowed_tool_entries(
    connection: sqlite3.Connection,
    user_id: str,
    scope: str,
    context_app_id: str | None = None,
) -> list[dict[str, Any]]:
    if scope in {"web", "none"}:
        return []
    if scope not in {"app", "all"}:
        raise ApiError("validation_error", "Unknown chat scope", 422, {"field": "scope"})
    registry = _registry()
    entries = _active_tool_entries(connection, registry)
    if scope == "app":
        if not context_app_id:
            raise ApiError(
                "validation_error",
                "app_id is required for app scope",
                422,
                {"field": "app_id"},
            )
        app_access(connection, context_app_id, user_id, "app.read")
        allowed_packages = app_package_keys(connection, context_app_id)
        return [
            item
            for item in entries
            if str(item.get("package_key") or "") in allowed_packages
        ]
    return entries


def list_tools(
    connection: sqlite3.Connection,
    user_id: str,
    scope: str,
    context_app_id: str | None = None,
) -> list[dict[str, Any]]:
    tools = []
    for item in allowed_tool_entries(connection, user_id, scope, context_app_id):
        value = item.get("value") or {}
        if not isinstance(value, dict):
            continue
        tools.append(
            {
                "key": str(value.get("key") or item.get("key") or ""),
                "name": str(value.get("name") or ""),
                "description": str(value.get("description") or ""),
                "parameters": value.get("parameters") or {},
                "scope": scope,
            }
        )
    return sorted(tools, key=lambda tool: tool["key"])


def execute_tool(
    connection: sqlite3.Connection,
    user_id: str,
    scope: str,
    tool_key: str,
    arguments: dict[str, Any] | None = None,
    *,
    context_app_id: str | None = None,
    request_id: str | None = None,
) -> Any:
    if scope in {"web", "none"}:
        raise ApiError(
            "forbidden",
            "Tools are not available in this scope",
            403,
        )
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise ApiError("validation_error", "Tool arguments must be an object", 422)
    args = dict(arguments)
    registry = _registry()
    entries = allowed_tool_entries(connection, user_id, scope, context_app_id)
    entry = next(
        (
            item
            for item in entries
            if str((item.get("value") or {}).get("key") or item.get("key") or "") == tool_key
        ),
        None,
    )
    if entry is None:
        raise ApiError("forbidden", "Tool is not available in this context", 403)
    if scope == "app":
        target_app_id = str(context_app_id or "")
    else:
        target_app_id = str(
            args.pop("app_id", None) or context_app_id or ""
        )
        if not target_app_id:
            raise ApiError(
                "validation_error",
                "app_id is required for tool execution in global scope",
                422,
                {"field": "app_id"},
            )
        allowed_keys = {
            str((item.get("value") or {}).get("key") or item.get("key") or "")
            for item in allowed_tool_entries(connection, user_id, "all", target_app_id)
            if str(item.get("package_key") or "") in app_package_keys(connection, target_app_id)
        }
        if tool_key not in allowed_keys:
            raise ApiError("forbidden", "Tool is not available for this app", 403)
    value = entry.get("value") or {}
    handler = value.get("handler") if isinstance(value, dict) else None
    if not callable(handler):
        raise ApiError("validation_error", "Tool handler is unavailable", 422)
    context = _context_for(connection, user_id, target_app_id, scope, request_id)
    try:
        return handler(context, args)
    except ApiError:
        raise
    except Exception as error:  # noqa: BLE001
        raise ApiError("upstream_error", f"Tool execution failed: {error}", 502) from error
