from __future__ import annotations

from typing import Any

from polyglav_hub.domain.permissions import app_access
from polyglav_hub.errors import ApiError

from . import services


def _context(context: Any, permission: str) -> tuple[str, str, str]:
    if not isinstance(context, dict):
        raise ApiError("validation_error", "Tool context is required", 422)
    app_id = str(context.get("app_id") or "")
    user_id = str(context.get("user_id") or "")
    if not app_id or not user_id:
        raise ApiError("validation_error", "Trusted app and user context are required", 422)
    app_access(context["connection"], app_id, user_id, permission)
    membership = context["connection"].execute(
        "SELECT role FROM memberships WHERE app_id = ? AND user_id = ?",
        (app_id, user_id),
    ).fetchone()
    return app_id, user_id, str(membership["role"]) if membership else ""


def _args(arguments: Any) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise ApiError("validation_error", "Tool arguments must be an object", 422)
    if "app_id" in arguments or "user_id" in arguments:
        raise ApiError("validation_error", "Tool arguments cannot override identity", 422)
    return arguments


def _search_tasks(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, user_id, role = _context(context, "content.read")
    args = _args(arguments)
    project_id = str(args.get("project_id") or "")
    if not project_id:
        raise ApiError("validation_error", "project_id is required", 422)
    return {
        "tasks": services.lookup_tasks(
            context["connection"], app_id, project_id, user_id,
            str(args.get("query") or ""), app_role=role,
        )
    }


def _create_task(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, user_id, role = _context(context, "content.write")
    args = _args(arguments)
    task = services.create_task(
        context["connection"],
        app_id,
        str(args.get("project_id") or ""),
        user_id,
        str(args.get("title") or ""),
        due_on=str(args.get("due_on") or "") or None,
        priority=str(args.get("priority") or "normal"),
        app_role=role,
    )
    return {"task": task}


def _set_task_status(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, user_id, role = _context(context, "content.write")
    args = _args(arguments)
    task = services.set_task_status(
        context["connection"],
        app_id,
        str(args.get("task_id") or ""),
        str(args.get("status") or ""),
        user_id,
        app_role=role,
    )
    return {"task": task}


def project_tools() -> list[dict[str, Any]]:
    return [
        {
            "key": "projects.search_tasks",
            "name": "Search project tasks",
            "description": "Search tasks in an accessible project.",
            "parameters": {"project_id": "string", "query": "string"},
            "handler": _search_tasks,
        },
        {
            "key": "projects.create_task",
            "name": "Create project task",
            "description": "Create a task in an accessible project.",
            "parameters": {"project_id": "string", "title": "string", "due_on": "string"},
            "handler": _create_task,
            "write": True,
        },
        {
            "key": "projects.set_task_status",
            "name": "Update project task status",
            "description": "Change the status of an accessible task.",
            "parameters": {"task_id": "string", "status": "string"},
            "handler": _set_task_status,
            "write": True,
        },
    ]
