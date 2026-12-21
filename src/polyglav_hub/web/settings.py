from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request
from flask import url_for

from ..auth import current_user
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.hub_permissions import (
    HUB_PERMISSIONS,
    create_hub_role,
    delete_hub_role,
    hub_can,
    list_hub_roles,
    require_hub_role,
    set_user_role_keys,
    update_hub_role,
)
from ..domain.hub_users import get_hub_user, list_hub_users, set_user_deleted, set_user_disabled
from ..domain.instance_settings import (
    EDITABLE_KEYS,
    deployment_summary,
    effective_settings,
    update_settings,
)
from ..domain.users import (
    get_user_by_email,
    list_administrators,
    set_administrator,
)
from ..errors import ApiError
from . import web_hub_any, web_hub_required

web_settings = Blueprint("web_settings", __name__)


def _tab_items(connection, user_id: str):
    items = []
    if hub_can(connection, user_id, "hub.settings.read") or hub_can(connection, user_id, "hub.settings.manage"):
        items.append(("info", "settings.tab_info"))
        items.append(("system", "settings.tab_system"))
    if hub_can(connection, user_id, "hub.roles.read") or hub_can(connection, user_id, "hub.roles.manage"):
        items.append(("roles", "settings.tab_roles"))
    if hub_can(connection, user_id, "hub.users.read") or hub_can(connection, user_id, "hub.users.manage"):
        items.append(("users", "settings.tab_users"))
    return items


def _render_settings(connection, user_id: str, active_tab: str, user_status: str = "active"):
    from polyglav_hub.i18n import t

    available = _tab_items(connection, user_id)
    keys = [item[0] for item in available]
    if active_tab not in keys:
        abort(403)
    tab_items = [
        {
            "label": t(label_key),
            "href": f"/settings?tab={key}",
            "active": key == active_tab,
        }
        for key, label_key in available
    ]
    context = {
        "active_tab": active_tab,
        "tab_items": tab_items,
        "version": current_app.config.get("VERSION", ""),
        "deployment": deployment_summary(current_app.config),
        "settings": effective_settings(connection),
        "users": [],
        "roles": [],
        "administrators": [],
        "hub_permissions": HUB_PERMISSIONS,
        "user_status": user_status,
    }
    if active_tab in {"roles", "users"}:
        context["roles"] = list_hub_roles(connection)
        context["hub_permissions"] = HUB_PERMISSIONS
    if active_tab == "users":
        context["users"], _total = list_hub_users(connection, status=user_status, limit=100)
    return render_template("settings/index.html", **context)


@web_settings.get("/settings")
@web_hub_any(
    (
        "hub.settings.read",
        "hub.settings.manage",
        "hub.users.read",
        "hub.users.manage",
        "hub.roles.read",
        "hub.roles.manage",
    )
)
def index():
    connection = get_db()
    user = current_user()
    assert user is not None
    available = [item[0] for item in _tab_items(connection, user["id"])]
    requested = str(request.args.get("tab") or "").strip()
    active = requested or (available[0] if available else "")
    user_status = str(request.args.get("status") or "active").strip()
    if user_status not in {"active", "deleted"}:
        user_status = "active"
    return _render_settings(connection, user["id"], active, user_status)


@web_settings.get("/settings/roles/new")
@web_hub_required("hub.roles.manage")
def role_new():
    connection = get_db()
    return render_template(
        "settings/role_editor.html",
        role=None,
        hub_permissions=HUB_PERMISSIONS,
    )


@web_settings.get("/settings/roles/<role_id>")
@web_hub_any(("hub.roles.read", "hub.roles.manage"))
def role_edit(role_id: str):
    connection = get_db()
    role = require_hub_role(connection, role_id)
    return render_template(
        "settings/role_editor.html",
        role=role,
        hub_permissions=HUB_PERMISSIONS,
    )

@web_settings.post("/settings")
@web_hub_required("hub.settings.manage")
def save():
    user = current_user()
    assert user is not None
    payload: dict[str, object] = {}
    for key in EDITABLE_KEYS:
        if key == "ALLOW_REGISTRATION":
            payload[key] = bool(request.form.get(key))
        elif key == "BASE_URL":
            payload[key] = str(request.form.get(key) or "")
        else:
            raw = str(request.form.get(key) or "").strip()
            try:
                payload[key] = int(raw)
            except ValueError:
                payload[key] = raw
    connection = get_db()
    try:
        with transaction(connection):
            update_settings(connection, user["id"], payload)
            write_audit(
                connection,
                user["id"],
                "instance.settings_updated",
                "instance",
                None,
                details={"keys": sorted(payload)},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/settings?tab=system")
    flash("Settings saved.", "success")
    return redirect("/settings?tab=system")


@web_settings.get("/settings/users/<user_id>")
@web_hub_any(("hub.users.read", "hub.users.manage"))
def user_edit(user_id: str):
    connection = get_db()
    user = get_hub_user(connection, user_id)
    return render_template(
        "settings/user_editor.html",
        target_user=user,
        roles=list_hub_roles(connection),
    )


@web_settings.post("/settings/users/<user_id>")
@web_hub_required("hub.users.manage")
def user_edit_submit(user_id: str):
    actor = current_user()
    assert actor is not None
    selected = request.form.getlist("roles")
    connection = get_db()
    try:
        with transaction(connection):
            assigned = set_user_role_keys(connection, actor["id"], user_id, selected)
            write_audit(
                connection,
                actor["id"],
                "hub.user_roles_updated",
                "user",
                user_id,
                details={"roles": [item["key"] for item in assigned]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/settings/users/{user_id}")
    flash("User roles saved.", "success")
    return redirect("/settings?tab=users")


@web_settings.post("/settings/users/<user_id>/delete")
@web_hub_required("hub.users.manage")
def user_delete_submit(user_id: str):
    actor = current_user()
    assert actor is not None
    connection = get_db()
    try:
        with transaction(connection):
            user = set_user_deleted(connection, actor["id"], user_id, True)
            write_audit(
                connection,
                actor["id"],
                "hub.user_deleted",
                "user",
                user_id,
                details={"email": user["email"]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/settings?tab=users")
    flash(f"Deleted {user['display_name']}.", "success")
    return redirect("/settings?tab=users")


@web_settings.post("/settings/users/<user_id>/restore")
@web_hub_required("hub.users.manage")
def user_restore_submit(user_id: str):
    actor = current_user()
    assert actor is not None
    connection = get_db()
    try:
        with transaction(connection):
            user = set_user_deleted(connection, actor["id"], user_id, False)
            write_audit(
                connection,
                actor["id"],
                "hub.user_restored",
                "user",
                user_id,
                details={"email": user["email"]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/settings?tab=users&status=deleted")
    flash(f"Restored {user['display_name']}.", "success")
    return redirect("/settings?tab=users")


@web_settings.post("/settings/admins")
@web_hub_required("hub.users.manage")
def grant_admin():
    actor = current_user()
    assert actor is not None
    email = str(request.form.get("email") or "").strip()
    connection = get_db()
    target = get_user_by_email(connection, email)
    if target is None:
        flash("User not found.", "error")
        return redirect("/settings?tab=users")
    try:
        with transaction(connection):
            updated = set_administrator(connection, actor["id"], target["id"], True)
            write_audit(
                connection,
                actor["id"],
                "instance.admin_granted",
                "user",
                target["id"],
                details={"email": updated["email"]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/settings?tab=users")
    flash(f"{updated['display_name']} is now an administrator.", "success")
    return redirect("/settings?tab=users")


@web_settings.post("/settings/admins/<user_id>/revoke")
@web_hub_required("hub.users.manage")
def revoke_admin(user_id: str):
    actor = current_user()
    assert actor is not None
    connection = get_db()
    try:
        with transaction(connection):
            updated = set_administrator(connection, actor["id"], user_id, False)
            write_audit(
                connection,
                actor["id"],
                "instance.admin_revoked",
                "user",
                user_id,
                details={"email": updated["email"]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/settings?tab=users")
    flash(f"{updated['display_name']} is no longer an administrator.", "success")
    return redirect("/settings?tab=users")


@web_settings.post("/settings/users/<user_id>/roles")
@web_hub_required("hub.users.manage")
def user_roles_submit(user_id: str):
    actor = current_user()
    assert actor is not None
    selected = request.form.getlist("roles")
    connection = get_db()
    try:
        with transaction(connection):
            assigned = set_user_role_keys(connection, actor["id"], user_id, selected)
            write_audit(
                connection,
                actor["id"],
                "hub.user_roles_updated",
                "user",
                user_id,
                details={"roles": [item["key"] for item in assigned]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/settings?tab=users")
    flash("User roles saved.", "success")
    return redirect("/settings?tab=users")


@web_settings.post("/settings/users/<user_id>/disable")
@web_hub_required("hub.users.manage")
def user_disable_submit(user_id: str):
    actor = current_user()
    assert actor is not None
    connection = get_db()
    try:
        with transaction(connection):
            user = set_user_disabled(connection, actor["id"], user_id, True)
            write_audit(
                connection,
                actor["id"],
                "hub.user_disabled",
                "user",
                user_id,
                details={"email": user["email"]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/settings?tab=users")
    flash(f"Disabled {user['display_name']}.", "success")
    return redirect("/settings?tab=users")


@web_settings.post("/settings/users/<user_id>/enable")
@web_hub_required("hub.users.manage")
def user_enable_submit(user_id: str):
    actor = current_user()
    assert actor is not None
    connection = get_db()
    try:
        with transaction(connection):
            user = set_user_disabled(connection, actor["id"], user_id, False)
            write_audit(
                connection,
                actor["id"],
                "hub.user_enabled",
                "user",
                user_id,
                details={"email": user["email"]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/settings?tab=users")
    flash(f"Enabled {user['display_name']}.", "success")
    return redirect("/settings?tab=users")


@web_settings.post("/settings/roles")
@web_hub_required("hub.roles.manage")
def role_create_submit():
    actor = current_user()
    assert actor is not None
    connection = get_db()
    try:
        with transaction(connection):
            role = create_hub_role(
                connection,
                actor["id"],
                key=request.form.get("key"),
                name=request.form.get("name"),
                description=request.form.get("description", ""),
                permissions=request.form.getlist("permissions"),
            )
            write_audit(
                connection,
                actor["id"],
                "hub.role_created",
                "hub_role",
                role["id"],
                details={"key": role["key"], "permissions": role["permissions"]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/settings/roles/new")
    flash(f"Created role {role['name']}.", "success")
    return redirect("/settings?tab=roles")


@web_settings.post("/settings/roles/<role_id>")
@web_hub_required("hub.roles.manage")
def role_update_submit(role_id: str):
    actor = current_user()
    assert actor is not None
    connection = get_db()
    try:
        with transaction(connection):
            role = update_hub_role(
                connection,
                role_id,
                name=request.form.get("name"),
                description=request.form.get("description", ""),
                permissions=request.form.getlist("permissions"),
            )
            write_audit(
                connection,
                actor["id"],
                "hub.role_updated",
                "hub_role",
                role_id,
                details={"key": role["key"]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/settings/roles/{role_id}")
    flash(f"Updated role {role['name']}.", "success")
    return redirect("/settings?tab=roles")


@web_settings.post("/settings/roles/<role_id>/delete")
@web_hub_required("hub.roles.manage")
def role_delete_submit(role_id: str):
    actor = current_user()
    assert actor is not None
    connection = get_db()
    try:
        with transaction(connection):
            delete_hub_role(connection, role_id)
            write_audit(
                connection,
                actor["id"],
                "hub.role_deleted",
                "hub_role",
                role_id,
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/settings?tab=roles")
    flash("Role deleted.", "success")
    return redirect("/settings?tab=roles")
