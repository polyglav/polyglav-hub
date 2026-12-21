from __future__ import annotations

import hashlib
import secrets
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Any, TypeVar

from flask import Flask, Response, current_app, g, request

from .db import get_db
from .domain.clock import new_id, now_iso
from .domain.instance_settings import current_setting
from .domain.permissions import app_access, can
from .domain.users import get_user, user_dict
from .errors import ApiError

F = TypeVar("F", bound=Callable[..., Any])


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def session_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "revoked_at": row["revoked_at"],
        "ip_address": row["ip_address"],
        "user_agent": row["user_agent"],
    }


def create_session(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    lifetime_days: int = 30,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> tuple[dict[str, Any], str]:
    raw_token = secrets.token_urlsafe(32)
    session_id = new_id()
    created = datetime.now(timezone.utc)
    expires = created + timedelta(days=max(1, int(lifetime_days)))
    connection.execute(
        """
        INSERT INTO user_sessions
            (id, user_id, token_hash, created_at, expires_at, ip_address, user_agent)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            session_id,
            user_id,
            hash_token(raw_token),
            created.isoformat(timespec="seconds"),
            expires.isoformat(timespec="seconds"),
            ip_address,
            user_agent[:512] if user_agent else None,
        ),
    )
    row = connection.execute("SELECT * FROM user_sessions WHERE id = ?", (session_id,)).fetchone()
    return session_dict(row) or {}, raw_token


def get_session(connection: sqlite3.Connection, session_id: str) -> sqlite3.Row | None:
    return connection.execute("SELECT * FROM user_sessions WHERE id = ?", (session_id,)).fetchone()


def resolve_session(connection: sqlite3.Connection, raw_token: str) -> dict[str, Any] | None:
    if not raw_token:
        return None
    row = connection.execute(
        "SELECT * FROM user_sessions WHERE token_hash = ?",
        (hash_token(raw_token),),
    ).fetchone()
    if row is None or row["revoked_at"] is not None:
        return None
    try:
        expires = datetime.fromisoformat(row["expires_at"])
    except ValueError:
        return None
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if expires <= datetime.now(timezone.utc):
        return None
    return session_dict(row)


def revoke_session(
    connection: sqlite3.Connection,
    session_id: str,
    *,
    revoked_at: str | None = None,
) -> bool:
    cursor = connection.execute(
        "UPDATE user_sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
        (revoked_at or now_iso(), session_id),
    )
    return cursor.rowcount > 0


def revoke_user_sessions(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    keep_session_id: str | None = None,
) -> int:
    now = now_iso()
    if keep_session_id is None:
        cursor = connection.execute(
            """
            UPDATE user_sessions
            SET revoked_at = ?
            WHERE user_id = ? AND revoked_at IS NULL
            """,
            (now, user_id),
        )
        return cursor.rowcount
    cursor = connection.execute(
        """
        UPDATE user_sessions
        SET revoked_at = ?
        WHERE user_id = ? AND revoked_at IS NULL AND id != ?
        """,
        (now, user_id, keep_session_id),
    )
    return cursor.rowcount


def set_session_cookie(response: Response, raw_token: str) -> Response:
    response.set_cookie(
        key=str(current_app.config["AUTH_COOKIE_NAME"]),
        value=raw_token,
        max_age=int(current_setting("SESSION_LIFETIME_DAYS", 30)) * 86400,
        httponly=True,
        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE")),
        samesite="Lax",
        path="/",
    )
    return response


def clear_session_cookie(response: Response) -> Response:
    response.delete_cookie(
        key=str(current_app.config["AUTH_COOKIE_NAME"]),
        httponly=True,
        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE")),
        samesite="Lax",
        path="/",
    )
    return response


def client_ip() -> str:
    return str(request.remote_addr or "")


def user_agent() -> str:
    return str(request.user_agent.string or "")[:512]


def current_user() -> dict[str, Any] | None:
    user = g.get("user")
    return dict(user) if user is not None else None


def current_auth_method() -> str | None:
    return g.get("auth_method")


def current_api_token() -> dict[str, Any] | None:
    token = g.get("api_token")
    return dict(token) if token is not None else None


def login_required(view: F) -> F:
    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        if current_user() is None:
            raise ApiError("unauthorized", "Authentication required", 401)
        return view(*args, **kwargs)

    return wrapped  # type: ignore[return-value]


def admin_required(view: F) -> F:
    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        user = current_user()
        if user is None:
            raise ApiError("unauthorized", "Authentication required", 401)
        if not user.get("is_admin"):
            raise ApiError("forbidden", "Instance administrator access required", 403)
        return view(*args, **kwargs)

    return wrapped  # type: ignore[return-value]


def hub_required(permission: str) -> Callable[[F], F]:
    def decorator(view: F) -> F:
        @wraps(view)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            user = current_user()
            if user is None:
                raise ApiError("unauthorized", "Authentication required", 401)
            from .domain.hub_permissions import require_hub_permission

            require_hub_permission(get_db(), user["id"], permission)
            return view(*args, **kwargs)

        return wrapped  # type: ignore[return-value]

    return decorator


def app_required(permission: str = "app.read") -> Callable[[F], F]:
    def decorator(view: F) -> F:
        @wraps(view)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            user = current_user()
            if user is None:
                raise ApiError("unauthorized", "Authentication required", 401)
            app_id = kwargs.get("app_id")
            if not app_id:
                raise ApiError("not_found", "App not found", 404)
            connection = get_db()
            app_data, membership = app_access(connection, str(app_id), user["id"], permission)
            g.app = app_data
            g.membership = membership
            g.role = membership["role"]
            return view(*args, **kwargs)

        return wrapped  # type: ignore[return-value]

    return decorator


def app_module_required(
    module_key: str,
    permission: str = "app.read",
) -> Callable[[F], F]:
    """Require app access plus a declared dependency on a module."""

    def decorator(view: F) -> F:
        @wraps(view)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            user = current_user()
            if user is None:
                raise ApiError("unauthorized", "Authentication required", 401)
            app_id = kwargs.get("app_id")
            if not app_id:
                raise ApiError("not_found", "App not found", 404)
            connection = get_db()
            app_data, membership = app_access(
                connection, str(app_id), user["id"], permission
            )
            from .extensions.dependencies import app_declares_module

            if not app_declares_module(connection, str(app_id), module_key):
                raise ApiError(
                    "not_found",
                    "Module is not available for this app",
                    404,
                    {"module": module_key},
                )
            g.app = app_data
            g.membership = membership
            g.role = membership["role"]
            return view(*args, **kwargs)

        return wrapped  # type: ignore[return-value]

    return decorator


def current_app_instance() -> dict[str, Any] | None:
    app_data = g.get("app")
    return dict(app_data) if app_data is not None else None


def current_membership() -> dict[str, Any] | None:
    membership = g.get("membership")
    return dict(membership) if membership is not None else None


def has_app_permission(permission: str) -> bool:
    membership = g.get("membership")
    if membership is None:
        return False
    return can(str(membership.get("role", "")), permission)


def init_auth(app: Flask) -> None:
    @app.before_request
    def load_auth_context() -> None:
        if g.get("user") is not None:
            return
        authorization = request.headers.get("Authorization", "")
        if authorization.startswith("Bearer "):
            raw_token = authorization[7:].strip()
            if not raw_token:
                return
            try:
                from .domain.tokens import resolve_token

                connection = get_db()
                api_token = resolve_token(connection, raw_token)
                if api_token is None:
                    return
                user = user_dict(get_user(connection, api_token["user_id"]))
            except sqlite3.Error:
                return
            if user is not None and not user.get("disabled_at") and not user.get("deleted_at"):
                g.user = user
                g.api_token = api_token
                g.auth_method = "bearer"
            return
        token = request.cookies.get(str(app.config["AUTH_COOKIE_NAME"]), "")
        if not token:
            return
        try:
            connection = get_db()
            session = resolve_session(connection, token)
            if session is None:
                return
            user = user_dict(get_user(connection, session["user_id"]))
        except sqlite3.Error:
            return
        if user is not None and not user.get("disabled_at") and not user.get("deleted_at"):
            g.user = user
            g.session = session
            g.auth_method = "cookie"
