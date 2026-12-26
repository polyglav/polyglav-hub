from __future__ import annotations

from flask import Blueprint, abort, flash, redirect, render_template, request
from polyglav_hub.auth import current_user
from polyglav_hub.db import get_db, transaction
from polyglav_hub.domain.app_settings import get_app_settings
from polyglav_hub.domain.permissions import can
from polyglav_hub.errors import ApiError
from polyglav_hub.i18n import t
from polyglav_hub.web import web_login_required
from polyglav_hub.web.apps import load_web_app
from polyglav_blocks import services as blocks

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


@projects_web.get("/a/<slug>/calendar")
@web_login_required
def calendar(slug: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    user = current_user()
    assert user is not None
    return render_template(
        "projects_app/calendar.html",
        app=app_data,
        membership=membership,
        events=services.calendar_events(
            connection, app_data["id"], user["id"], str(membership["role"])
        ),
    )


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
    app_role = str(membership["role"])
    can_manage_access = app_role in {"owner", "admin"} or role in {"owner", "manager"}
    grants = (
        services.list_access_grants(connection, app_data["id"], project_id, user["id"], app_role)
        if can_manage_access
        else []
    )
    app_users = (
        connection.execute(
            """
            SELECT users.id, users.display_name, users.email
            FROM memberships JOIN users ON users.id = memberships.user_id
            WHERE memberships.app_id = ? ORDER BY users.display_name, users.email
            """,
            (app_data["id"],),
        ).fetchall()
        if can_manage_access
        else []
    )
    app_settings, _declared = get_app_settings(connection, app_data["id"])
    tasks = services.list_tasks(
        connection, app_data["id"], project_id, user["id"], str(membership["role"])
    )
    return render_template(
        "projects_app/detail.html",
        app=app_data,
        membership=membership,
        project=dict(project),
        role=role,
        tasks=tasks,
        task_progress=services.task_progress_map(connection, app_data["id"], project_id),
        progress=services.project_progress(connection, app_data["id"], project_id),
        task_lookup=bool(app_settings.get("task_block_lookup", True)),
        milestones=services.list_milestones(
            connection, app_data["id"], project_id, user["id"], str(membership["role"])
        ),
        protocols=services.list_protocols(
            connection, app_data["id"], project_id, user["id"], str(membership["role"])
        ),
        documents=services.list_project_pages(connection, app_data["id"], "document", project_id),
        grants=grants,
        app_users=app_users,
        can_manage_access=can_manage_access,
        can_write=can(str(membership["role"]), "content.write") and role in {"owner", "manager", "editor"},
    )


@projects_web.post("/a/<slug>/projects/<project_id>/access")
@web_login_required
def grant_project_access(slug: str, project_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            services.grant_access(
                connection,
                app_data["id"],
                project_id,
                user["id"],
                "user",
                str(request.form.get("user_id") or ""),
                str(request.form.get("role") or "viewer"),
            )
    except ApiError as error:
        flash(error.message, "error")
    return redirect(f"/a/{slug}/projects/{project_id}")


@projects_web.post("/a/<slug>/projects/<project_id>/access/<grant_id>/revoke")
@web_login_required
def revoke_project_access(slug: str, project_id: str, grant_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            services.require_project_role(
                connection, app_data["id"], project_id, user["id"], "manager", str(membership["role"])
            )
            grant = connection.execute(
                "SELECT * FROM project_access_grants WHERE id = ? AND app_id = ? AND project_id = ? AND deleted_at IS NULL",
                (grant_id, app_data["id"], project_id),
            ).fetchone()
            if grant is None:
                raise ApiError("not_found", "Access grant not found", 404)
            services.revoke_access(
                connection,
                app_data["id"],
                project_id,
                user["id"],
                str(grant["subject_type"]),
                str(grant["subject_id"]),
            )
    except ApiError as error:
        flash(error.message, "error")
    return redirect(f"/a/{slug}/projects/{project_id}")


@projects_web.post("/a/<slug>/projects/<project_id>/documents")
@web_login_required
def create_document(slug: str, project_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            created = services.create_project_page(
                connection,
                app_data["id"],
                user["id"],
                str(request.form.get("title") or ""),
                project_id=project_id,
                kind="document",
                app_role=str(membership["role"]),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/projects/{project_id}")
    return redirect(f"/a/{slug}/projects/{project_id}/documents/{created['page_id']}")


@projects_web.get("/a/<slug>/projects/<project_id>/documents/<page_id>")
@web_login_required
def document(slug: str, project_id: str, page_id: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    user = current_user()
    assert user is not None
    try:
        services.require_project_role(
            connection, app_data["id"], project_id, user["id"], "viewer", str(membership["role"])
        )
        tracked = services.require_project_page(
            connection, app_data["id"], page_id, "document", project_id=project_id
        )
    except ApiError:
        abort(404)
    project = services._project(connection, app_data["id"], project_id)
    return _render_project_page(
        connection, app_data, membership, tracked, project=dict(project), kind="document"
    )


@projects_web.post("/a/<slug>/notes")
@web_login_required
def create_note(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            created = services.create_project_page(
                connection,
                app_data["id"],
                user["id"],
                str(request.form.get("title") or ""),
                kind="note",
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}")
    return redirect(f"/a/{slug}/notes/{created['page_id']}")


@projects_web.get("/a/<slug>/notes/<page_id>")
@web_login_required
def note(slug: str, page_id: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    try:
        tracked = services.require_project_page(connection, app_data["id"], page_id, "note")
    except ApiError:
        abort(404)
    return _render_project_page(connection, app_data, membership, tracked, project=None, kind="note")


def _render_project_page(connection, app_data, membership, tracked, *, project, kind):
    user = current_user()
    assert user is not None
    page_id = str(tracked["page_id"])
    app_settings, _declared = get_app_settings(connection, app_data["id"])
    return render_template(
        "projects_app/page.html",
        app=app_data,
        membership=membership,
        project=project,
        tracked=tracked,
        kind=kind,
        blocks=blocks.list_blocks(
            connection, app_data["id"], "pages.page", page_id, actor_id=user["id"]
        ),
        block_types=blocks.block_types(),
        task_lookup=bool(app_settings.get("task_block_lookup", True)),
        can_write=can(str(membership["role"]), "content.write"),
    )


@projects_web.get("/a/<slug>/projects/<project_id>/protocols/<protocol_id>")
@web_login_required
def protocol(slug: str, project_id: str, protocol_id: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    user = current_user()
    assert user is not None
    try:
        protocol_data = services.require_protocol(
            connection,
            app_data["id"],
            protocol_id,
            project_id,
            user["id"],
            str(membership["role"]),
        )
    except ApiError:
        abort(404)
    project = services._project(connection, app_data["id"], project_id)
    app_settings, _declared = get_app_settings(connection, app_data["id"])
    page_id = str(protocol_data["page_id"])
    return render_template(
        "projects_app/protocol.html",
        app=app_data,
        membership=membership,
        project=dict(project),
        protocol=protocol_data,
        blocks=blocks.list_blocks(
            connection, app_data["id"], "pages.page", page_id, actor_id=user["id"]
        ),
        block_types=blocks.block_types(),
        task_lookup=bool(app_settings.get("task_block_lookup", True)),
        can_write=can(str(membership["role"]), "content.write"),
    )


@projects_web.post("/a/<slug>/projects/<project_id>/protocols")
@web_login_required
def create_protocol(slug: str, project_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            created = services.create_protocol(
                connection,
                app_data["id"],
                project_id,
                user["id"],
                str(request.form.get("title") or ""),
                str(request.form.get("starts_at") or ""),
                str(request.form.get("ends_at") or ""),
                str(request.form.get("timezone") or "UTC"),
                app_role=str(membership["role"]),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/projects/{project_id}")
    return redirect(f"/a/{slug}/projects/{project_id}/protocols/{created['id']}")


@projects_web.post("/a/<slug>/projects/<project_id>/tasks")
@web_login_required
def create_task(slug: str, project_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            services.create_task(
                connection,
                app_data["id"],
                project_id,
                user["id"],
                str(request.form.get("title") or ""),
                milestone_id=str(request.form.get("milestone_id") or "") or None,
                due_on=str(request.form.get("due_on") or "").strip() or None,
                priority=str(request.form.get("priority") or "normal"),
                app_role=str(membership["role"]),
            )
    except ApiError as error:
        flash(error.message, "error")
    return redirect(f"/a/{slug}/projects/{project_id}")


@projects_web.post("/a/<slug>/projects/<project_id>/tasks/<task_id>/status")
@web_login_required
def task_status(slug: str, project_id: str, task_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            services.set_task_status(
                connection,
                app_data["id"],
                task_id,
                str(request.form.get("status") or "open"),
                user["id"],
                app_role=str(membership["role"]),
            )
    except ApiError as error:
        flash(error.message, "error")
    return redirect(f"/a/{slug}/projects/{project_id}")


@projects_web.post("/a/<slug>/projects/<project_id>/milestones")
@web_login_required
def create_milestone(slug: str, project_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            services.create_milestone(
                connection,
                app_data["id"],
                project_id,
                user["id"],
                str(request.form.get("title") or ""),
                due_on=str(request.form.get("due_on") or "").strip() or None,
                app_role=str(membership["role"]),
            )
    except ApiError as error:
        flash(error.message, "error")
    return redirect(f"/a/{slug}/projects/{project_id}")


def landing(context):
    from flask import render_template as render
    from markupsafe import Markup

    app_data = context.get("app") or {}
    membership = context.get("membership") or {}
    connection = get_db()
    user = current_user()
    projects = []
    notes = []
    if app_data.get("id") and user:
        projects = services.list_projects(
            connection,
            str(app_data["id"]),
            str(user["id"]),
            str(membership.get("role") or ""),
        )
        notes = services.list_project_pages(connection, str(app_data["id"]), "note")
    return Markup(
        render(
            "projects_app/landing.html",
            app=app_data,
            projects=projects,
            notes=notes,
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
