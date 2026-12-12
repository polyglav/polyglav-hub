from __future__ import annotations

from flask import Blueprint, Response, request

from ..auth import app_required, client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.app_settings import get_app_settings, set_app_settings
from ..domain.audit import write_audit
from .responses import success

app_settings_api = Blueprint("app_settings_api", __name__)


@app_settings_api.get("/api/v1/apps/<app_id>/settings")
@app_required("app.settings.manage")
def get_settings(app_id: str) -> tuple[Response, int]:
    settings, declared = get_app_settings(get_db(), app_id)
    return success({"settings": settings, "declared": declared})


@app_settings_api.patch("/api/v1/apps/<app_id>/settings")
@app_required("app.settings.manage")
def patch_settings(app_id: str) -> tuple[Response, int]:
    actor = current_user()
    assert actor is not None
    payload = request.get_json(silent=True)
    updates = payload.get("settings") if isinstance(payload, dict) else None
    connection = get_db()
    with transaction(connection):
        settings, declared = set_app_settings(
            connection,
            app_id,
            updates,
            actor_id=actor["id"],
        )
        write_audit(
            connection,
            actor["id"],
            "app.settings_updated",
            "app",
            app_id,
            app_id=app_id,
            details={
                "keys": sorted(updates.keys()) if isinstance(updates, dict) else []
            },
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"settings": settings, "declared": declared})
