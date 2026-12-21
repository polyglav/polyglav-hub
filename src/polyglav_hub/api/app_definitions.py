from __future__ import annotations

from flask import Blueprint, Response

from ..auth import client_ip, current_user, hub_required, login_required, user_agent
from ..db import get_db, transaction
from ..domain.apps import install_from_catalog
from ..domain.audit import write_audit
from ..extensions.dependencies import catalog_definitions
from .responses import success

app_definitions_api = Blueprint(
    "app_definitions_api",
    __name__,
    url_prefix="/api/v1/app-definitions",
)


def _definition_payload(definition: dict) -> dict:
    keys = (
        "key",
        "package_key",
        "name",
        "slug",
        "version",
        "description",
        "icon",
        "join_policy",
        "depends_on",
        "permissions",
        "settings",
        "nav",
        "installed",
        "installed_app_id",
        "installable",
        "diagnostics",
    )
    return {key: definition.get(key) for key in keys}


@app_definitions_api.get("")
@login_required
def index() -> tuple[Response, int]:
    connection = get_db()
    definitions = [
        _definition_payload(item) for item in catalog_definitions(connection)
    ]
    return success({"app_definitions": definitions})


@app_definitions_api.post("/<definition_key>/install")
@hub_required("hub.apps.install")
def install(definition_key: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        app_data = install_from_catalog(connection, user["id"], definition_key)
        write_audit(
            connection,
            user["id"],
            "app.installed",
            "app",
            app_data["id"],
            app_id=app_data["id"],
            details={
                "definition_key": app_data["definition_key"],
                "definition_version": app_data["definition_version"],
            },
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"app": app_data}, 201)
