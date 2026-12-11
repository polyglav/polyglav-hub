from __future__ import annotations

from flask import Blueprint, Response, current_app, g, request

from ..auth import (
    clear_session_cookie,
    client_ip,
    create_session,
    current_auth_method,
    current_user,
    login_required,
    revoke_session,
    set_session_cookie,
    user_agent,
)
from ..csrf import issue_csrf_token, set_csrf_cookie
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.rate_limit import (
    enforce_rate_limit,
    login_limiter,
    register_limiter,
)
from ..domain.instance_settings import current_setting
from ..domain.users import (
    authenticate,
    count_users,
    create_user,
    normalize_email,
)
from ..errors import ApiError
from .responses import success

auth_api = Blueprint("auth_api", __name__, url_prefix="/api/v1/auth")


@auth_api.get("/csrf")
def csrf_token() -> tuple[Response, int]:
    token = issue_csrf_token()
    response, status = success({"csrf_token": token})
    set_csrf_cookie(response, token)
    return response, status


@auth_api.post("/register")
def register() -> tuple[Response, int]:
    if not current_setting("ALLOW_REGISTRATION", True):
        raise ApiError("forbidden", "Registration is disabled", 403)
    payload = request.get_json(silent=True) or {}
    ip = client_ip()
    agent = user_agent()
    enforce_rate_limit(
        register_limiter,
        f"ip:{ip}",
        int(current_app.config["REGISTER_RATE_LIMIT"]),
        float(current_app.config["REGISTER_RATE_WINDOW"]),
    )
    connection = get_db()
    with transaction(connection):
        is_admin = count_users(connection) == 0
        user = create_user(
            connection,
            payload.get("email"),
            payload.get("display_name"),
            payload.get("password"),
            is_admin=is_admin,
            min_password_length=int(current_setting("PASSWORD_MIN_LENGTH", 10)),
        )
        session, raw_token = create_session(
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
    response, status = success({"user": user, "session": session}, 201)
    set_session_cookie(response, raw_token)
    return response, status


@auth_api.post("/login")
def login() -> tuple[Response, int]:
    payload = request.get_json(silent=True) or {}
    email = normalize_email(payload.get("email"))
    password = payload.get("password")
    if not isinstance(password, str):
        password = ""
    ip = client_ip()
    agent = user_agent()
    limit = int(current_app.config["LOGIN_RATE_LIMIT"])
    window = float(current_app.config["LOGIN_RATE_WINDOW"])
    enforce_rate_limit(login_limiter, f"ip:{ip}", limit, window)
    if email:
        enforce_rate_limit(login_limiter, f"email:{email}", limit, window)
    connection = get_db()
    with transaction(connection):
        user = authenticate(connection, email, password)
        if user is None:
            raise ApiError("unauthorized", "Invalid email or password", 401)
        session, raw_token = create_session(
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
    response, status = success({"user": user, "session": session})
    set_session_cookie(response, raw_token)
    return response, status


@auth_api.post("/logout")
@login_required
def logout() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    ip = client_ip()
    agent = user_agent()
    connection = get_db()
    if current_auth_method() == "cookie" and g.get("session") is not None:
        session_id = g.session["id"]
        with transaction(connection):
            revoke_session(connection, session_id)
            write_audit(
                connection,
                user["id"],
                "auth.logout",
                "user",
                user["id"],
                ip_address=ip,
                user_agent=agent,
            )
    response, status = success({"ok": True})
    clear_session_cookie(response)
    return response, status


@auth_api.get("/session")
@login_required
def session_info() -> tuple[Response, int]:
    user = current_user()
    session = g.get("session") if current_auth_method() == "cookie" else None
    token = g.get("api_token") if current_auth_method() == "bearer" else None
    return success(
        {
            "user": user,
            "auth_method": current_auth_method(),
            "session": session,
            "api_token": token,
        }
    )
