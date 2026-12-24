from __future__ import annotations

from flask import Blueprint, abort, flash, redirect, render_template, request
from polyglav_hub.auth import current_user
from polyglav_hub.db import get_db, transaction
from polyglav_hub.domain.permissions import can
from polyglav_hub.errors import ApiError
from polyglav_hub.i18n import t
from polyglav_hub.web import web_login_required
from polyglav_hub.web.apps import load_web_app

from . import services

projects_web = Blueprint("projects_web", __name__)


@projects_web.post("/a/<slug>/projects")
@web_login_required
def create(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    title = str(request.form.get("title") or "").strip()
    try:
        with transaction(connection):
            project = services.create_project(
                connection,
                app_data["id"],
                user["id"],
                title,
                description=str(request.form.get("description") or ""),
                planned_on=str(request.form.get("planned_on") or "").strip() or None,
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}")
    return redirect(f"/a/{slug}/projects/{project['id']}")


@projects_web.get("/a/<slug>/projects/<project_id>")
@web_login_required
def detail(slug: str, project_id: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    user = current_user()
    assert user is not None
    try:
        role = services.require_project_role(
            connection, app_data["id"], project_id, user["id"], "viewer", str(membership["role"])
        )
    except ApiError:
        abort(404)
    project = services._project(connection, app_data["id"], project_id)
    return render_template(
        "projects_app/detail.html",
        app=app_data,
        membership=membership,
        project=dict(project),
        role=role,
        tasks=services.list_tasks(
            connection, app_data["id"], project_id, user["id"], str(membership["role"])
        ),
        milestones=services.list_milestones(
            connection, app_data["id"], project_id, user["id"], str(membership["role"])
        ),
        can_write=can(str(membership["role"]), "content.write"),
    )


def landing(context):
    from flask import render_template as render
    from markupsafe import Markup

    app_data = context.get("app") or {}
    membership = context.get("membership") or {}
    connection = get_db()
    user = current_user()
    projects = []
    if app_data.get("id") and user:
        projects = services.list_projects(
            connection,
            str(app_data["id"]),
            str(user["id"]),
            str(membership.get("role") or ""),
        )
    return Markup(
        render(
            "projects_app/landing.html",
            app=app_data,
            projects=projects,
            can_write=can(str(membership.get("role") or ""), "content.write"),
        )
    )


def sidebar(context):
    from flask import render_template as render
    from markupsafe import Markup

    app_data = context.get("app") or {}
    membership = context.get("membership") or {}
    connection = get_db()
    user = current_user()
    projects = []
    if app_data.get("id") and user:
        projects = services.list_projects(
            connection,
            str(app_data["id"]),
            str(user["id"]),
            str(membership.get("role") or ""),
        )
    return Markup(
        render(
            "projects_app/sidebar.html",
            app=app_data,
            projects=projects,
            request_path=request.path,
        )
    )


def head(context):
    from markupsafe import Markup

    slug = str(context.get("slug") or "")
    if not slug:
        return ""
    return Markup(
        f'<link rel="stylesheet" href="/a/{slug}/packages/projects-app/static/projects-app.css">'
        f'<script type="module" src="/a/{slug}/packages/projects-app/static/projects-app.js"></script>'
    )
