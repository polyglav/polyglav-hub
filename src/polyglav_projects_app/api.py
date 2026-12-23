from __future__ import annotations

from flask import Blueprint, Response, request

from polyglav_hub.api.responses import success
from polyglav_hub.auth import app_required, current_membership, current_user
from polyglav_hub.db import get_db, transaction
from polyglav_hub.errors import ApiError

from . import services

projects_api = Blueprint("projects_api", __name__)


def _body() -> dict:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Request body must be an object", 422)
    return payload


def _app_role() -> str:
    membership = current_membership() or {}
    return str(membership.get("role") or "")


def _user_id() -> str:
    user = current_user()
    if user is None:
        raise ApiError("unauthorized", "Authentication required", 401)
    return str(user["id"])


@projects_api.get("/api/v1/apps/<app_id>/projects/tasks/lookup")
@app_required("content.read")
def task_lookup(app_id: str) -> tuple[Response, int]:
    project_id = str(request.args.get("project_id") or "")
    if not project_id:
        raise ApiError("validation_error", "project_id is required", 422)
    tasks = services.lookup_tasks(
        get_db(),
        app_id,
        project_id,
        _user_id(),
        str(request.args.get("q") or ""),
        app_role=_app_role(),
    )
    return success({"tasks": tasks})


@projects_api.post("/api/v1/apps/<app_id>/projects/task-blocks")
@app_required("content.write")
def link_task_block(app_id: str) -> tuple[Response, int]:
    payload = _body()
    project_id = str(payload.get("project_id") or "")
    block_id = str(payload.get("block_id") or "")
    if not project_id or not block_id:
        raise ApiError("validation_error", "project_id and block_id are required", 422)
    connection = get_db()
    with transaction(connection):
        result = services.link_task_block(
            connection,
            app_id,
            project_id,
            _user_id(),
            block_id,
            task_id=str(payload["task_id"]) if payload.get("task_id") else None,
            link_kind=str(payload.get("link_kind") or "reference"),
            create_title=str(payload["title"]) if payload.get("title") else None,
            app_role=_app_role(),
        )
    return success(result, 201)


@projects_api.put("/api/v1/apps/<app_id>/projects/tasks/<task_id>/status")
@app_required("content.write")
def task_status(app_id: str, task_id: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        task = services.set_task_status(
            connection,
            app_id,
            task_id,
            str(payload.get("status") or ""),
            _user_id(),
            app_role=_app_role(),
        )
    return success({"task": task})
