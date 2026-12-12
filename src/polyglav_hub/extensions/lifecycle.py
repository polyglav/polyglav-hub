from __future__ import annotations

import sqlite3
from typing import Any

from ..domain.audit import write_audit
from ..domain.clock import now_iso
from ..errors import ApiError
from .catalog import (
    dependency_map,
    get_module,
    get_package,
    list_app_definitions,
    list_modules,
    require_module,
    require_package,
)
from .dependencies import active_dependents, requirements_diagnostics


def _conflict(message: str, details: dict[str, Any]) -> ApiError:
    return ApiError("conflict", message, 409, details)


def enable_module(
    connection: sqlite3.Connection,
    key: str,
    *,
    actor_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict[str, Any]:
    module = require_module(connection, key)
    package = require_package(connection, module["package_key"])
    if not package["enabled"]:
        raise _conflict(
            "Enable the owning package before enabling its module",
            {
                "diagnostics": [
                    {
                        "code": "package_disabled",
                        "message": f"Package {package['key']} is disabled",
                        "package_key": package["key"],
                    }
                ]
            },
        )
    diagnostics = requirements_diagnostics(
        connection,
        dependency_map(connection, "module", key),
    )
    if diagnostics:
        raise _conflict(
            "Module dependencies are not satisfied",
            {"diagnostics": diagnostics},
        )
    if not module["enabled"]:
        connection.execute(
            "UPDATE modules SET enabled = 1, updated_at = ? WHERE key = ?",
            (now_iso(), key),
        )
        if actor_id is not None:
            write_audit(
                connection,
                actor_id,
                "module.enabled",
                "module",
                key,
                details={"package_key": module["package_key"], "version": module["version"]},
                ip_address=ip_address,
                user_agent=user_agent,
            )
    return get_module(connection, key) or {}


def disable_module(
    connection: sqlite3.Connection,
    key: str,
    *,
    actor_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict[str, Any]:
    module = require_module(connection, key)
    dependents = active_dependents(
        connection,
        key,
        exclude_owner=("module", key),
    )
    if dependents:
        raise _conflict(
            "Module is required by active dependents",
            {"dependents": dependents},
        )
    if module["enabled"]:
        connection.execute(
            "UPDATE modules SET enabled = 0, updated_at = ? WHERE key = ?",
            (now_iso(), key),
        )
        if actor_id is not None:
            write_audit(
                connection,
                actor_id,
                "module.disabled",
                "module",
                key,
                details={"package_key": module["package_key"], "version": module["version"]},
                ip_address=ip_address,
                user_agent=user_agent,
            )
    return get_module(connection, key) or {}


def _package_installed_apps(connection: sqlite3.Connection, package_key: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT apps.id, apps.definition_key
        FROM apps
        JOIN app_definitions ON app_definitions.key = apps.definition_key
        WHERE app_definitions.package_key = ?
        ORDER BY apps.id
        """,
        (package_key,),
    ).fetchall()
    return [
        {
            "owner_kind": "app",
            "owner_key": row["id"],
            "definition_key": row["definition_key"],
        }
        for row in rows
    ]


def enable_package(
    connection: sqlite3.Connection,
    key: str,
    *,
    actor_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict[str, Any]:
    package = require_package(connection, key)
    if not package["enabled"]:
        connection.execute(
            "UPDATE packages SET enabled = 1, updated_at = ? WHERE key = ?",
            (now_iso(), key),
        )
        if actor_id is not None:
            write_audit(
                connection,
                actor_id,
                "package.enabled",
                "package",
                key,
                details={"version": package["version"]},
                ip_address=ip_address,
                user_agent=user_agent,
            )
    return get_package(connection, key) or {}


def disable_package(
    connection: sqlite3.Connection,
    key: str,
    *,
    actor_id: str | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict[str, Any]:
    package = require_package(connection, key)
    dependents = _package_installed_apps(connection, key)
    for module in list_modules(connection):
        if module["package_key"] != key:
            continue
        dependents.extend(
            active_dependents(
                connection,
                module["key"],
                exclude_owner=("module", module["key"]),
            )
        )
    if dependents:
        raise _conflict(
            "Package is required by active installed apps or dependents",
            {"dependents": dependents},
        )
    if package["enabled"]:
        connection.execute(
            "UPDATE packages SET enabled = 0, updated_at = ? WHERE key = ?",
            (now_iso(), key),
        )
        if actor_id is not None:
            write_audit(
                connection,
                actor_id,
                "package.disabled",
                "package",
                key,
                details={"version": package["version"]},
                ip_address=ip_address,
                user_agent=user_agent,
            )
    return get_package(connection, key) or {}


def package_details(connection: sqlite3.Connection, key: str) -> dict[str, Any] | None:
    package = get_package(connection, key)
    if package is None:
        return None
    modules = [item for item in list_modules(connection) if item["package_key"] == key]
    definitions = [
        item for item in list_app_definitions(connection) if item["package_key"] == key
    ]
    return {**package, "modules": modules, "app_definitions": definitions}
