from __future__ import annotations

from flask import Blueprint, Response, current_app, request

from ..auth import client_ip, current_user, login_required, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.dashboard import (
    effective_layout,
    has_custom_layout,
    reset_layout,
    save_layout,
)
from .responses import success

dashboard_api = Blueprint("dashboard_api", __name__, url_prefix="/api/v1/dashboard")


def _registry():
    return current_app.extensions.get("extensions")


@dashboard_api.get("")
@login_required
def show() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    return success(
        {
            "widgets": effective_layout(connection, user["id"], registry=_registry()),
            "customized": has_custom_layout(connection, user["id"]),
        }
    )


@dashboard_api.put("")
@login_required
def update() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    with transaction(connection):
        widgets = save_layout(
            connection,
            user["id"],
            payload.get("widgets"),
            registry=_registry(),
        )
        write_audit(
            connection,
            user["id"],
            "dashboard.updated",
            "dashboard",
            user["id"],
            details={"widgets": [item["key"] for item in widgets]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"widgets": widgets, "customized": True})


@dashboard_api.delete("")
@login_required
def reset() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        widgets = reset_layout(connection, user["id"], registry=_registry())
        write_audit(
            connection,
            user["id"],
            "dashboard.reset",
            "dashboard",
            user["id"],
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"widgets": widgets, "customized": False})
