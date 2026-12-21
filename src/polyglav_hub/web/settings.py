from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request

from ..auth import current_user
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.hub_permissions import (
    HUB_PERMISSIONS,
    create_hub_role,
    delete_hub_role,
    hub_can,
    list_hub_roles,
    set_user_role_keys,
    update_hub_role,
)
from ..domain.hub_users import list_hub_users, set_user_disabled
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
    users, _total = list_hub_users(connection, limit=100)
    return render_template(
        "settings/index.html",
        settings=effective_settings(connection),
        deployment=deployment_summary(current_app.config),
        administrators=list_administrators(connection),
        users=users,
        roles=list_hub_roles(connection),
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
        return redirect("/settings")
    flash("Settings saved.", "success")
    return redirect("/settings")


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
        return redirect("/settings")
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
        return redirect("/settings")
    flash(f"{updated['display_name']} is now an administrator.", "success")
    return redirect("/settings")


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
        return redirect("/settings")
    flash(f"{updated['display_name']} is no longer an administrator.", "success")
    return redirect("/settings")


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
        return redirect("/settings")
    flash("User roles saved.", "success")
    return redirect("/settings")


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
        return redirect("/settings")
    flash(f"Disabled {user['display_name']}.", "success")
    return redirect("/settings")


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
        return redirect("/settings")
    flash(f"Enabled {user['display_name']}.", "success")
    return redirect("/settings")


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
        return redirect("/settings")
    flash(f"Created role {role['name']}.", "success")
    return redirect("/settings")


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
        return redirect("/settings")
    flash(f"Updated role {role['name']}.", "success")
    return redirect("/settings")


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
        return redirect("/settings")
    flash("Role deleted.", "success")
    return redirect("/settings")
