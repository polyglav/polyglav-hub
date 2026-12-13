from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request

from ..auth import current_user
from ..db import get_db, transaction
from ..domain.audit import write_audit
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
from . import web_admin_required

web_settings = Blueprint("web_settings", __name__)


@web_settings.get("/settings")
@web_admin_required
def index():
    connection = get_db()
    return render_template(
        "settings/index.html",
        settings=effective_settings(connection),
        deployment=deployment_summary(current_app.config),
        administrators=list_administrators(connection),
    )


@web_settings.post("/settings")
@web_admin_required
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
@web_admin_required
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
@web_admin_required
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
