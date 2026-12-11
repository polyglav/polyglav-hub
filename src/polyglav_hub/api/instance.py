from __future__ import annotations

from flask import Blueprint, Response, current_app, request

from ..auth import admin_required, client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.instance_settings import (
    deployment_summary,
    effective_settings,
    update_settings,
)
from .responses import success

instance_api = Blueprint("instance_api", __name__, url_prefix="/api/v1/instance")


@instance_api.get("/settings")
@admin_required
def get_settings() -> tuple[Response, int]:
    connection = get_db()
    return success(
        {
            "settings": effective_settings(connection),
            "deployment": deployment_summary(current_app.config),
        }
    )


@instance_api.patch("/settings")
@admin_required
def patch_settings() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        from ..errors import ApiError

        raise ApiError("validation_error", "Settings body must be an object", 422)
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        settings = update_settings(connection, user["id"], payload)
        write_audit(
            connection,
            user["id"],
            "instance.settings_updated",
            "instance",
            None,
            details={"keys": sorted(payload)},
            ip_address=ip,
            user_agent=agent,
        )
    return success(
        {
            "settings": settings,
            "deployment": deployment_summary(current_app.config),
        }
    )
