from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request

from ..auth import client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.access_requests import list_user_access_requests, request_app_access
from ..domain.portability import import_app_archive
from ..domain.app_visibility import is_app_visible, set_app_visibility
from ..domain.apps import (
    get_app,
    install_from_catalog,
    join_open_app,
    enable_app,
    get_membership,
    list_apps_for_user,
    list_disabled_apps_for_user,
    list_unavailable_apps,
)
from ..domain.audit import write_audit
from ..domain.hub_permissions import hub_can
from ..domain.permissions import app_access, can, require_permission
from ..errors import ApiError
from ..extensions.catalog import get_app_definition, get_package
from ..extensions.dependencies import catalog_definitions
from ..errors import ApiError as WebApiError
from . import web_login_required

web_apps = Blueprint("web_apps", __name__)


def _enrich_apps(connection, apps: list[dict]) -> list[dict]:
    enriched = []
    for item in apps:
        data = dict(item)
        definition = get_app_definition(connection, str(item.get("definition_key") or ""))
        package = (
            get_package(connection, definition["package_key"]) if definition else None
        )
        data["package_key"] = package["key"] if package else None
        data["package_name"] = package["name"] if package else None
        data["icon"] = definition["icon"] if definition else "layers"
        enriched.append(data)
    return enriched


def load_web_app(connection, slug: str, permission: str = "app.read") -> tuple[dict, dict]:
    user = current_user()
    assert user is not None
    row = connection.execute(
        "SELECT * FROM apps WHERE slug = ? AND disabled_at IS NULL",
        (slug.strip().lower(),),
    ).fetchone()
    if row is None:
        from ..errors import ApiError as Error

        raise Error("not_found", "App not found", 404)
    app_data, membership = app_access(connection, row["id"], user["id"], permission)
    g.app = app_data
    g.membership = membership
    g.role = membership["role"]
    return app_data, membership


@web_apps.get("/apps")
@web_login_required
def index():
    user = current_user()
    assert user is not None
    connection = get_db()
    apps = _enrich_apps(connection, list_apps_for_user(connection, user["id"]))
    unavailable = _enrich_apps(connection, list_unavailable_apps(connection, user["id"]))
    pending = {
        item["app_id"]
        for item in list_user_access_requests(connection, user["id"])
        if item["status"] == "pending"
    }
    disabled_apps = _enrich_apps(
        connection, list_disabled_apps_for_user(connection, user["id"])
    )
    return render_template(
        "apps/index.html",
        apps=apps,
        unavailable=unavailable,
        pending_requests=pending,
        disabled_apps=disabled_apps,
    )


@web_apps.get("/apps/catalog")
@web_login_required
def catalog():
    connection = get_db()
    definitions = []
    for item in catalog_definitions(connection):
        definition = dict(item)
        package = get_package(connection, definition["package_key"])
        definition["package_name"] = package["name"] if package else None
        definition["package_version"] = package["version"] if package else None
        user = current_user()
        assert user is not None
        installed_slug = None
        hidden = False
        member = False
        can_manage = False
        installed_disabled = False
        if definition["installed_app_id"]:
            installed_row = connection.execute(
                "SELECT * FROM apps WHERE id = ?", (str(definition["installed_app_id"]),)
            ).fetchone()
            if installed_row is not None:
                installed_slug = str(installed_row["slug"])
                installed_disabled = installed_row["disabled_at"] is not None
                hidden = not is_app_visible(connection, str(installed_row["id"]), user["id"])
                membership = get_membership(connection, str(installed_row["id"]), user["id"])
                member = membership is not None
                can_manage = bool(
                    membership is not None
                    and can(str(membership["role"]), "app.settings.manage")
                )
        definition["installed_slug"] = installed_slug
        definition["installed_hidden"] = hidden
        definition["installed_member"] = member
        definition["installed_disabled"] = installed_disabled
        definition["can_manage"] = can_manage
        definitions.append(definition)
    return render_template("apps/catalog.html", definitions=definitions)


@web_apps.post("/apps/catalog/<definition_key>/install")
@web_login_required
def install(definition_key: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    if not hub_can(connection, user["id"], "hub.apps.install"):
        abort(403)
    try:
        with transaction(connection):
            app_data = install_from_catalog(connection, user["id"], definition_key)
            write_audit(
                connection,
                user["id"],
                "app.installed",
                "app",
                app_data["id"],
                app_id=app_data["id"],
                details={
                    "definition_key": app_data["definition_key"],
                    "definition_version": app_data["definition_version"],
                },
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/apps/catalog")
    flash(f"Installed {app_data['name']}.", "success")
    return redirect(f"/a/{app_data['slug']}")


@web_apps.post("/apps/<app_id>/join")
@web_login_required
def join(app_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    try:
        with transaction(connection):
            app_data = join_open_app(connection, app_id, user["id"])
            write_audit(
                connection,
                user["id"],
                "app.joined",
                "app",
                app_id,
                app_id=app_id,
                details={"role": app_data.get("role")},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/apps")
    flash(f"Joined {app_data['name']}.", "success")
    return redirect(f"/a/{app_data['slug']}")


@web_apps.post("/apps/<app_id>/request-access")
@web_login_required
def request_access(app_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    try:
        with transaction(connection):
            item = request_app_access(
                connection,
                app_id,
                user["id"],
                request.form.get("message", ""),
            )
            write_audit(
                connection,
                user["id"],
                "access_request.created",
                "app_access_request",
                item["id"],
                app_id=app_id,
                details={"status": item["status"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/apps")
    flash("Access request sent.", "success")
    return redirect("/apps")


@web_apps.get("/a/<slug>")
@web_login_required
def show(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug)
    definition = get_app_definition(connection, str(app_data["definition_key"]))
    package = get_package(connection, definition["package_key"]) if definition else None
    nav_items = []
    if definition is not None:
        for item in definition.get("nav") or []:
            route = str(item.get("route") or "").strip()
            if route.startswith("/"):
                route = route[1:]
            href = f"/a/{app_data['slug']}" + (f"/{route}" if route else "")
            nav_items.append(
                {
                    "key": item.get("key", ""),
                    "label": item.get("label", ""),
                    "icon": item.get("icon", "layers"),
                    "href": href,
                    "active": request.path == href
                    or request.path.startswith(href.rstrip("/") + "/"),
                }
            )
    member_count = int(
        connection.execute(
            "SELECT COUNT(*) FROM memberships WHERE app_id = ?", (app_data["id"],)
        ).fetchone()[0]
    )
    return render_template(
        "apps/show.html",
        app=app_data,
        membership=membership,
        definition=definition,
        package=package,
        nav_items=nav_items,
        member_count=member_count,
    )


@web_apps.post("/apps/<app_id>/enable")
@web_login_required
def enable(app_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    row = get_app(connection, app_id, include_disabled=True)
    if row is None:
        from ..errors import ApiError as Error

        raise Error("not_found", "App not found", 404)
    membership = get_membership(connection, app_id, user["id"])
    if membership is None:
        raise ApiError("forbidden", "You do not have access to this app", 403)
    require_permission(membership["role"], "app.settings.manage")
    with transaction(connection):
        app_data = enable_app(connection, app_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "app.enabled",
            "app",
            app_id,
            app_id=app_id,
            details={"role": membership["role"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    flash(f"Enabled {app_data['name']}.", "success")
    return redirect(f"/a/{app_data['slug']}")


@web_apps.post("/apps/<app_id>/hide")
@web_login_required
def hide_app(app_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    if get_app(connection, app_id, include_disabled=True) is None:
        from ..errors import ApiError as Error

        raise Error("not_found", "App not found", 404)
    with transaction(connection):
        set_app_visibility(connection, app_id, user["id"], False, actor_id=user["id"])
        write_audit(
            connection,
            user["id"],
            "app.visibility_updated",
            "app",
            app_id,
            app_id=app_id,
            details={"visible": False, "user_id": user["id"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    flash("App hidden.", "success")
    return redirect("/apps/catalog")


@web_apps.post("/apps/<app_id>/show")
@web_login_required
def show_app(app_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    if get_app(connection, app_id, include_disabled=True) is None:
        from ..errors import ApiError as Error

        raise Error("not_found", "App not found", 404)
    with transaction(connection):
        set_app_visibility(connection, app_id, user["id"], True, actor_id=user["id"])
        write_audit(
            connection,
            user["id"],
            "app.visibility_updated",
            "app",
            app_id,
            app_id=app_id,
            details={"visible": True, "user_id": user["id"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    flash("App shown.", "success")
    return redirect("/apps/catalog")


@web_apps.get("/apps/import")
@web_login_required
def import_page():
    return render_template("apps/import.html")


@web_apps.post("/apps/import")
@web_login_required
def import_submit():
    user = current_user()
    assert user is not None
    upload = request.files.get("file")
    if upload is None:
        flash("Archive file is required.", "error")
        return redirect("/apps/import")
    payload = upload.stream.read(int(current_app.config.get("MAX_ARCHIVE_BYTES", 50 * 1024 * 1024)) + 1)
    connection = get_db()
    try:
        with transaction(connection):
            result = import_app_archive(
                connection,
                payload,
                owner_id=user["id"],
                data_dir=current_app.config["DATA_DIR"],
            )
            write_audit(
                connection,
                user["id"],
                "app.imported",
                "app",
                result["app"]["id"],
                app_id=result["app"]["id"],
                details={
                    "definition_key": result["app"]["definition_key"],
                    "files": result["files"],
                    "comments": result["comments"],
                },
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except WebApiError as error:
        flash(error.message, "error")
        return redirect("/apps/import")
    flash(f"Imported {result['app']['name']}.", "success")
    return redirect(f"/a/{result['app']['slug']}")
