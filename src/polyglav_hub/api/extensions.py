from __future__ import annotations

from flask import Blueprint, Response

from ..auth import client_ip, current_user, hub_required, user_agent
from ..db import get_db, transaction
from ..extensions.catalog import (
    list_app_definitions,
    list_dependencies,
    list_modules,
    list_packages,
)
from ..extensions.lifecycle import (
    disable_module,
    disable_package,
    enable_module,
    enable_package,
)
from .responses import success

extensions_api = Blueprint("extensions_api", __name__, url_prefix="/api/v1/extensions")


def _safe_package(package: dict) -> dict:
    return {
        key: value
        for key, value in package.items()
        if key not in {"entry", "migrations_path", "manifest_path"}
    }


def _safe_module(module: dict) -> dict:
    return {key: value for key, value in module.items() if key != "manifest"}


def _safe_definition(definition: dict) -> dict:
    return {key: value for key, value in definition.items() if key != "manifest"}


@extensions_api.get("/packages")
@hub_required("hub.packages.read")
def packages() -> tuple[Response, int]:
    connection = get_db()
    return success(
        {
            "packages": [_safe_package(item) for item in list_packages(connection)],
            "modules": [_safe_module(item) for item in list_modules(connection)],
            "app_definitions": [
                _safe_definition(item) for item in list_app_definitions(connection)
            ],
            "dependencies": list_dependencies(connection),
        }
    )


@extensions_api.post("/packages/<key>/enable")
@hub_required("hub.packages.manage")
def package_enable(key: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        package = enable_package(
            connection,
            key,
            actor_id=user["id"],
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"package": _safe_package(package)})


@extensions_api.post("/packages/<key>/disable")
@hub_required("hub.packages.manage")
def package_disable(key: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        package = disable_package(
            connection,
            key,
            actor_id=user["id"],
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"package": _safe_package(package)})


@extensions_api.post("/modules/<key>/enable")
@hub_required("hub.packages.manage")
def module_enable(key: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        module = enable_module(
            connection,
            key,
            actor_id=user["id"],
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"module": _safe_module(module)})


@extensions_api.post("/modules/<key>/disable")
@hub_required("hub.packages.manage")
def module_disable(key: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        module = disable_module(
            connection,
            key,
            actor_id=user["id"],
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"module": _safe_module(module)})
