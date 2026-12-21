from __future__ import annotations

from urllib.parse import quote

from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar

from flask import abort, redirect
from flask import request

from ..auth import current_user

F = TypeVar("F", bound=Callable[..., Any])


def web_login_required(view: F) -> F:
    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        if current_user() is None:
            target = "/login"
            if request.method == "GET" and request.full_path not in {"/?", "/"}:
                target += "?next=" + quote(request.full_path.rstrip("?"), safe="/")
            return redirect(target)
        return view(*args, **kwargs)

    return wrapped  # type: ignore[return-value]


def web_admin_required(view: F) -> F:
    @wraps(view)
    def wrapped(*args: Any, **kwargs: Any) -> Any:
        user = current_user()
        if user is None:
            return redirect("/login")
        if not user.get("is_admin"):
            abort(403)
        return view(*args, **kwargs)

    return wrapped  # type: ignore[return-value]


def web_hub_required(permission: str):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None:
                return redirect("/login")
            from ..db import get_db
            from ..domain.hub_permissions import hub_can

            if not hub_can(get_db(), str(user["id"]), permission):
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def web_hub_any(permissions: tuple[str, ...]):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None:
                return redirect("/login")
            from ..db import get_db
            from ..domain.hub_permissions import hub_can

            connection = get_db()
            if not any(hub_can(connection, str(user["id"]), item) for item in permissions):
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator
