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


@projects_api.get("/api/v1/apps/<app_id>/projects/projects")
@app_required("content.read")
def list_projects(app_id: str) -> tuple[Response, int]:
    projects = services.list_projects(get_db(), app_id, _user_id(), _app_role())
    return success({"projects": projects})


@projects_api.post("/api/v1/apps/<app_id>/projects/projects")
@app_required("content.write")
def create_project(app_id: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        project = services.create_project(
            connection,
            app_id,
            _user_id(),
            str(payload.get("title") or ""),
            description=str(payload.get("description") or ""),
            planned_on=str(payload["planned_on"]) if payload.get("planned_on") else None,
        )
    return success({"project": project}, 201)


@projects_api.get("/api/v1/apps/<app_id>/projects/projects/<project_id>")
@app_required("content.read")
def project_detail(app_id: str, project_id: str) -> tuple[Response, int]:
    connection = get_db()
    role = services.require_project_role(
        connection, app_id, project_id, _user_id(), "viewer", _app_role()
    )
    project = services._project(connection, app_id, project_id)
    tasks = services.list_tasks(connection, app_id, project_id, _user_id(), _app_role())
    progress = services.task_progress_map(connection, app_id, project_id)
    for task in tasks:
        task["progress"] = progress.get(task["id"])
    return success(
        {
            "project": dict(project),
            "role": role,
            "tasks": tasks,
            "progress": services.project_progress(connection, app_id, project_id),
            "milestones": services.list_milestones(
                connection, app_id, project_id, _user_id(), _app_role()
            ),
        }
    )


@projects_api.patch("/api/v1/apps/<app_id>/projects/projects/<project_id>")
@app_required("content.write")
def update_project(app_id: str, project_id: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        project = services.update_project(
            connection,
            app_id,
            project_id,
            _user_id(),
            title=str(payload["title"]) if "title" in payload else None,
            description=str(payload["description"]) if "description" in payload else None,
            status=str(payload["status"]) if "status" in payload else None,
            planned_on=str(payload["planned_on"]) if "planned_on" in payload else None,
            app_role=_app_role(),
        )
    return success({"project": project})


@projects_api.get("/api/v1/apps/<app_id>/projects/projects/<project_id>/tasks")
@app_required("content.read")
def list_tasks(app_id: str, project_id: str) -> tuple[Response, int]:
    tasks = services.list_tasks(
        get_db(), app_id, project_id, _user_id(), _app_role()
    )
    return success({"tasks": tasks})


@projects_api.post("/api/v1/apps/<app_id>/projects/projects/<project_id>/tasks")
@app_required("content.write")
def create_task(app_id: str, project_id: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        task = services.create_task(
            connection,
            app_id,
            project_id,
            _user_id(),
            str(payload.get("title") or ""),
            parent_id=str(payload["parent_id"]) if payload.get("parent_id") else None,
            milestone_id=str(payload["milestone_id"]) if payload.get("milestone_id") else None,
            due_on=str(payload["due_on"]) if payload.get("due_on") else None,
            priority=str(payload.get("priority") or "normal"),
            app_role=_app_role(),
        )
    return success({"task": task}, 201)


@projects_api.get("/api/v1/apps/<app_id>/projects/projects/<project_id>/milestones")
@app_required("content.read")
def list_milestones(app_id: str, project_id: str) -> tuple[Response, int]:
    return success(
        {
            "milestones": services.list_milestones(
                get_db(), app_id, project_id, _user_id(), _app_role()
            )
        }
    )


@projects_api.post("/api/v1/apps/<app_id>/projects/projects/<project_id>/milestones")
@app_required("content.write")
def create_milestone(app_id: str, project_id: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        milestone = services.create_milestone(
            connection,
            app_id,
            project_id,
            _user_id(),
            str(payload.get("title") or ""),
            due_on=str(payload["due_on"]) if payload.get("due_on") else None,
            app_role=_app_role(),
        )
    return success({"milestone": milestone}, 201)


@projects_api.get("/api/v1/apps/<app_id>/projects/projects/<project_id>/protocols")
@app_required("content.read")
def list_protocols(app_id: str, project_id: str) -> tuple[Response, int]:
    return success(
        {
            "protocols": services.list_protocols(
                get_db(), app_id, project_id, _user_id(), _app_role()
            )
        }
    )


@projects_api.post("/api/v1/apps/<app_id>/projects/projects/<project_id>/protocols")
@app_required("content.write")
def create_protocol(app_id: str, project_id: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        protocol = services.create_protocol(
            connection,
            app_id,
            project_id,
            _user_id(),
            str(payload.get("title") or ""),
            str(payload.get("starts_at") or ""),
            str(payload.get("ends_at") or ""),
            str(payload.get("timezone") or "UTC"),
            app_role=_app_role(),
        )
    return success({"protocol": protocol}, 201)


@projects_api.put("/api/v1/apps/<app_id>/projects/tasks/<task_id>/assignee")
@app_required("content.write")
def assign_task(app_id: str, task_id: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        task = services.assign_task_person(
            connection,
            app_id,
            task_id,
            str(payload.get("person_id") or ""),
            _user_id(),
            app_role=_app_role(),
        )
    return success({"task": task})


@projects_api.get("/api/v1/apps/<app_id>/projects/custom-fields/<entity_type>")
@app_required("content.read")
def list_custom_fields(app_id: str, entity_type: str) -> tuple[Response, int]:
    return success(
        {"fields": services.list_custom_fields(get_db(), app_id, entity_type)}
    )


@projects_api.post("/api/v1/apps/<app_id>/projects/custom-fields/<entity_type>")
@app_required("content.write")
def add_custom_field(app_id: str, entity_type: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        field = services.add_custom_field(
            connection,
            app_id,
            _user_id(),
            entity_type,
            str(payload.get("name") or ""),
            str(payload.get("type") or "text"),
            options=payload.get("options") if isinstance(payload.get("options"), list) else None,
        )
    return success({"field": field}, 201)


@projects_api.put("/api/v1/apps/<app_id>/projects/custom-fields/<entity_type>/<entity_id>")
@app_required("content.write")
def set_custom_field_values(app_id: str, entity_type: str, entity_id: str) -> tuple[Response, int]:
    payload = _body()
    values = payload.get("values")
    if not isinstance(values, dict):
        raise ApiError("validation_error", "values must be an object", 422)
    connection = get_db()
    with transaction(connection):
        record = services.set_custom_field_value(
            connection, app_id, _user_id(), entity_type, entity_id, values
        )
    return success({"record": record})


@projects_api.get("/api/v1/apps/<app_id>/projects/directory")
@app_required("content.read")
def directory(app_id: str) -> tuple[Response, int]:
    return success(services.list_directory(get_db(), app_id))


@projects_api.post("/api/v1/apps/<app_id>/projects/people")
@app_required("content.write")
def create_person(app_id: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        person = services.create_person(
            connection,
            app_id,
            _user_id(),
            str(payload.get("name") or ""),
            email=str(payload.get("email") or ""),
            kind=str(payload.get("kind") or "external"),
            company_id=str(payload["company_id"]) if payload.get("company_id") else None,
            user_id=str(payload["user_id"]) if payload.get("user_id") else None,
        )
    return success({"person": person}, 201)


@projects_api.post("/api/v1/apps/<app_id>/projects/companies")
@app_required("content.write")
def create_company(app_id: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        company = services.create_company(
            connection,
            app_id,
            _user_id(),
            str(payload.get("name") or ""),
            url=str(payload.get("url") or ""),
            kind=str(payload.get("kind") or "company"),
            location_id=str(payload["location_id"]) if payload.get("location_id") else None,
        )
    return success({"company": company}, 201)


@projects_api.post("/api/v1/apps/<app_id>/projects/locations")
@app_required("content.write")
def create_location(app_id: str) -> tuple[Response, int]:
    payload = _body()
    connection = get_db()
    with transaction(connection):
        location = services.create_location(
            connection,
            app_id,
            _user_id(),
            str(payload.get("name") or ""),
            kind=str(payload.get("kind") or "location"),
            url=str(payload.get("url") or ""),
            parent_id=str(payload["parent_id"]) if payload.get("parent_id") else None,
            company_id=str(payload["company_id"]) if payload.get("company_id") else None,
        )
    return success({"location": location}, 201)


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
            protocol_id=str(payload["protocol_id"]) if payload.get("protocol_id") else None,
            app_role=_app_role(),
        )
    return success(result, 201)


@projects_api.get("/api/v1/apps/<app_id>/projects/task-blocks/<block_id>")
@app_required("content.read")
def task_block(app_id: str, block_id: str) -> tuple[Response, int]:
    link = services.task_block_link(get_db(), app_id, block_id, _user_id(), _app_role())
    return success({"link": link})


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
