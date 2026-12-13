from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request

from ..auth import (
    client_ip,
    current_auth_method,
    current_user,
    revoke_user_sessions,
    user_agent,
)
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.instance_settings import current_setting
from ..domain.users import change_password, update_user_profile
from ..errors import ApiError
from . import web_login_required

web_account = Blueprint("web_account", __name__)


@web_account.get("/profile")
@web_login_required
def profile():
    return render_template("account/profile.html")


@web_account.post("/profile")
@web_login_required
def profile_submit():
    user = current_user()
    assert user is not None
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    try:
        with transaction(connection):
            updated = update_user_profile(
                connection,
                user["id"],
                display_name=request.form.get("display_name"),
                email=request.form.get("email"),
            )
            write_audit(
                connection,
                user["id"],
                "user.profile_updated",
                "user",
                user["id"],
                details={"fields": ["display_name", "email"]},
                ip_address=ip,
                user_agent=agent,
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/profile")
    flash("Profile saved.", "success")
    return redirect("/profile")


@web_account.post("/profile/password")
@web_login_required
def password_submit():
    user = current_user()
    assert user is not None
    new_password = str(request.form.get("new_password") or "")
    confirm = str(request.form.get("confirm_password") or "")
    if new_password != confirm:
        flash("Passwords do not match", "error")
        return redirect("/profile")
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    try:
        with transaction(connection):
            change_password(
                connection,
                user["id"],
                str(request.form.get("current_password") or ""),
                new_password,
                min_password_length=int(current_setting("PASSWORD_MIN_LENGTH", 10)),
            )
            keep = g.session["id"] if current_auth_method() == "cookie" and g.get("session") else None
            revoke_user_sessions(connection, user["id"], keep_session_id=keep)
            write_audit(
                connection,
                user["id"],
                "user.password_changed",
                "user",
                user["id"],
                ip_address=ip,
                user_agent=agent,
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/profile")
    flash("Password updated.", "success")
    return redirect("/profile")
