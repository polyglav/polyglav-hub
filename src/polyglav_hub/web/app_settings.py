from __future__ import annotations

from flask import Blueprint, Response, current_app, flash, redirect, render_template, request

from ..auth import client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.app_settings import get_app_settings, set_app_settings
from ..domain.apps import disable_app, update_app
from ..domain.portability import export_app_archive
from ..domain.uninstall import remove_file_blobs, uninstall_app
from ..domain.audit import write_audit
from ..errors import ApiError
from ..extensions.catalog import get_app_definition, get_package
from . import web_login_required
from .apps import load_web_app

web_app_settings = Blueprint("web_app_settings", __name__)


def _parse_settings(declared: dict, form) -> dict:
    updates: dict = {}
    for key, schema in declared.items():
        field = f"setting-{key}"
        expected = schema.get("type")
        if expected == "boolean":
            updates[key] = form.get(field) == "1"
        elif expected == "integer":
            raw = str(form.get(field) or "").strip()
            try:
                updates[key] = int(raw)
            except ValueError:
                raise ApiError(
                    "validation_error", f"{key} must be an integer", 422, {"field": field}
                ) from None
        elif expected == "number":
            raw = str(form.get(field) or "").strip()
            try:
                value = float(raw)
            except ValueError:
                raise ApiError(
                    "validation_error", f"{key} must be a number", 422, {"field": field}
                ) from None
            updates[key] = int(value) if value.is_integer() else value
        else:
            updates[key] = str(form.get(field) or "")
    return updates


@web_app_settings.get("/a/<slug>/settings")
@web_login_required
def settings(slug: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.settings.manage")
    definition = get_app_definition(connection, str(app_data["definition_key"]))
    package = get_package(connection, definition["package_key"]) if definition else None
    settings_values, declared = get_app_settings(connection, app_data["id"])
    return render_template(
        "apps/settings.html",
        app=app_data,
        membership=membership,
        definition=definition,
        package=package,
        settings=settings_values,
        declared=declared,
        active_tab="general",
    )


@web_app_settings.post("/a/<slug>/settings")
@web_login_required
def settings_submit(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    action = str(request.form.get("action") or "save").strip()
    app_data, _membership = load_web_app(
        connection, slug, "app.delete" if action == "uninstall" else "app.settings.manage"
    )
    definition = get_app_definition(connection, str(app_data["definition_key"]))
    _settings_values, declared = get_app_settings(connection, app_data["id"])
    try:
        if action == "uninstall":
            with transaction(connection):
                result = uninstall_app(
                    connection,
                    app_data["id"],
                    user["id"],
                    confirm_slug=request.form.get("confirm_slug"),
                    archive_confirmed=request.form.get("archive_confirmed") == "1",
                )
                write_audit(
                    connection,
                    user["id"],
                    "app.uninstalled",
                    "app",
                    app_data["id"],
                    app_id=app_data["id"],
                    details={"slug": app_data["slug"]},
                    ip_address=client_ip(),
                    user_agent=user_agent(),
                )
            remove_file_blobs(current_app.config["DATA_DIR"], result["storage_paths"])
            flash(f"Uninstalled {app_data['name']}.", "success")
            return redirect("/apps")
        if action == "disable":
            with transaction(connection):
                disable_app(connection, app_data["id"], user["id"])
                write_audit(
                    connection,
                    user["id"],
                    "app.disabled",
                    "app",
                    app_data["id"],
                    app_id=app_data["id"],
                    ip_address=client_ip(),
                    user_agent=user_agent(),
                )
            flash(f"Disabled {app_data['name']}.", "success")
            return redirect("/apps")
        updates = _parse_settings(declared, request.form)
        with transaction(connection):
            updated = update_app(
                connection,
                app_data["id"],
                description=request.form.get("description"),
                join_policy=request.form.get("join_policy"),
                actor_id=user["id"],
            )
            effective, _ = set_app_settings(
                connection, app_data["id"], updates, actor_id=user["id"]
            )
            write_audit(
                connection,
                user["id"],
                "app.updated",
                "app",
                app_data["id"],
                app_id=app_data["id"],
                details={"fields": ["description", "join_policy"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
            if updates:
                write_audit(
                    connection,
                    user["id"],
                    "app.settings_updated",
                    "app",
                    app_data["id"],
                    app_id=app_data["id"],
                    details={"keys": sorted(updates)},
                    ip_address=client_ip(),
                    user_agent=user_agent(),
                )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/settings")
    flash("App settings saved.", "success")
    return redirect(f"/a/{updated['slug']}/settings")


@web_app_settings.get("/a/<slug>/export")
@web_login_required
def export_archive(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.export")
    archive = export_app_archive(
        connection, app_data["id"], data_dir=current_app.config["DATA_DIR"]
    )
    with transaction(connection):
        write_audit(
            connection,
            user["id"],
            "app.exported",
            "app",
            app_data["id"],
            app_id=app_data["id"],
            details={"size_bytes": len(archive)},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    response = Response(archive, mimetype="application/zip")
    response.headers["Content-Disposition"] = (
        f'attachment; filename="app-export-{app_data["slug"]}.zip"'
    )
    return response
