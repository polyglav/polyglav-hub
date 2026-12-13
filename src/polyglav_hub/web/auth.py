from __future__ import annotations

from urllib.parse import urlsplit

from flask import Blueprint, g, redirect, render_template, request

from ..auth import (
    clear_session_cookie,
    client_ip,
    create_session,
    current_auth_method,
    current_user,
    revoke_session,
    set_session_cookie,
    user_agent,
)
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.instance_settings import current_setting
from ..domain.rate_limit import enforce_rate_limit, login_limiter, register_limiter
from ..domain.users import authenticate, count_users, create_user, normalize_email
from ..errors import ApiError

web_auth = Blueprint("web_auth", __name__)


def _safe_next(value: str | None) -> str:
    target = str(value or "").strip()
    if not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/home"
    parsed = urlsplit(target)
    if parsed.scheme or parsed.netloc:
        return "/home"
    return target


@web_auth.get("/")
def index():
    if current_user() is None:
        return redirect("/login")
    return redirect("/home")


@web_auth.get("/login")
def login():
    if current_user() is not None:
        return redirect("/home")
    next_url = str(request.args.get("next") or "")
    return render_template("auth/login.html", next_url=next_url)


@web_auth.post("/login")
def login_submit():
    email = normalize_email(request.form.get("email"))
    password = str(request.form.get("password") or "")
    next_url = str(request.form.get("next") or "")
    ip = client_ip()
    agent = user_agent()
    connection = get_db()
    try:
        limit = int(current_setting("LOGIN_RATE_LIMIT", 5))
        window = float(current_setting("LOGIN_RATE_WINDOW", 300))
        enforce_rate_limit(login_limiter, f"ip:{ip}", limit, window)
        if email:
            enforce_rate_limit(login_limiter, f"email:{email}", limit, window)
        with transaction(connection):
            user = authenticate(connection, email, password)
            if user is None:
                raise ApiError("unauthorized", "Invalid email or password", 401)
            _session, raw_token = create_session(
                connection,
                user["id"],
                lifetime_days=int(current_setting("SESSION_LIFETIME_DAYS", 30)),
                ip_address=ip,
                user_agent=agent,
            )
            write_audit(
                connection,
                user["id"],
                "auth.login",
                "user",
                user["id"],
                ip_address=ip,
                user_agent=agent,
            )
    except ApiError as error:
        return (
            render_template("auth/login.html", email=email, next_url=next_url, error=error.message),
            error.status,
        )
    response = redirect(_safe_next(next_url))
    set_session_cookie(response, raw_token)
    return response


@web_auth.get("/register")
def register():
    if current_user() is not None:
        return redirect("/home")
    return render_template("auth/register.html", next_url=str(request.args.get("next") or ""))


@web_auth.post("/register")
def register_submit():
    display_name = str(request.form.get("display_name") or "")
    email = normalize_email(request.form.get("email"))
    password = str(request.form.get("password") or "")
    confirm = str(request.form.get("confirm_password") or "")
    next_url = str(request.form.get("next") or "")
    ip = client_ip()
    agent = user_agent()
    connection = get_db()
    try:
        if not current_setting("ALLOW_REGISTRATION", True):
            raise ApiError("forbidden", "Registration is disabled", 403)
        enforce_rate_limit(
            register_limiter,
            f"ip:{ip}",
            int(current_setting("REGISTER_RATE_LIMIT", 3)),
            float(current_setting("REGISTER_RATE_WINDOW", 3600)),
        )
        if password != confirm:
            raise ApiError(
                "validation_error", "Passwords do not match", 422, {"field": "confirm_password"}
            )
        with transaction(connection):
            is_admin = count_users(connection) == 0
            user = create_user(
                connection,
                email,
                display_name,
                password,
                is_admin=is_admin,
                min_password_length=int(current_setting("PASSWORD_MIN_LENGTH", 10)),
            )
            _session, raw_token = create_session(
                connection,
                user["id"],
                lifetime_days=int(current_setting("SESSION_LIFETIME_DAYS", 30)),
                ip_address=ip,
                user_agent=agent,
            )
            write_audit(
                connection,
                user["id"],
                "auth.register",
                "user",
                user["id"],
                details={"is_admin": is_admin},
                ip_address=ip,
                user_agent=agent,
            )
    except ApiError as error:
        return (
            render_template(
                "auth/register.html",
                email=email,
                display_name=display_name,
                next_url=next_url,
                error=error.message,
            ),
            error.status,
        )
    response = redirect(_safe_next(next_url))
    set_session_cookie(response, raw_token)
    return response


@web_auth.post("/logout")
def logout():
    user = current_user()
    if user is None:
        return redirect("/login")
    connection = get_db()
    if current_auth_method() == "cookie" and g.get("session") is not None:
        with transaction(connection):
            revoke_session(connection, g.session["id"])
            write_audit(
                connection,
                user["id"],
                "auth.logout",
                "user",
                user["id"],
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    response = redirect("/login")
    clear_session_cookie(response)
    return response
