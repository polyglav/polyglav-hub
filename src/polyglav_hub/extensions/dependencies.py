from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from typing import Any

from .catalog import (
    dependency_map,
    get_app_definition,
    get_module,
    get_package,
    list_app_definitions,
    list_dependencies,
    list_modules,
)
from .manifest import ManifestError, satisfies


def app_module_dependencies(
    connection: sqlite3.Connection,
    app_id: str,
) -> set[str]:
    """Return direct and transitive module dependencies declared by an app."""
    pending = list(dependency_map(connection, "app", app_id))
    seen: set[str] = set()
    while pending:
        module_key = str(pending.pop())
        if module_key in seen:
            continue
        seen.add(module_key)
        pending.extend(dependency_map(connection, "module", module_key))
    return seen


def app_declares_module(
    connection: sqlite3.Connection,
    app_id: str,
    module_key: str,
) -> bool:
    return module_key in app_module_dependencies(connection, app_id)


def app_module_constraints(
    connection: sqlite3.Connection,
    app_id: str,
    definition: Mapping[str, Any] | None = None,
) -> dict[str, str]:
    """Return direct and transitive module constraints for an installed app."""
    constraints: dict[str, str] = {}
    if definition is not None:
        constraints.update(
            {str(key): str(value) for key, value in (definition.get("depends_on") or {}).items()}
        )
    constraints.update(dependency_map(connection, "app", app_id))
    pending = list(constraints)
    seen: set[str] = set()
    while pending:
        module_key = str(pending.pop())
        if module_key in seen:
            continue
        seen.add(module_key)
        for dependency_key, constraint in dependency_map(connection, "module", module_key).items():
            if dependency_key not in constraints:
                constraints[dependency_key] = constraint
                pending.append(dependency_key)
    return constraints


def app_package_keys(
    connection: sqlite3.Connection,
    app_id: str,
) -> set[str]:
    """Return package keys contributing to an installed app instance."""
    allowed: set[str] = set()
    row = connection.execute(
        "SELECT definition_key FROM apps WHERE id = ?", (app_id,)
    ).fetchone()
    if row is not None:
        definition = get_app_definition(connection, str(row["definition_key"]))
        if definition is not None:
            allowed.add(str(definition["package_key"]))
    for module_key in app_module_dependencies(connection, app_id):
        module = get_module(connection, module_key)
        if module is not None:
            allowed.add(str(module["package_key"]))
    return allowed


def diagnostic(
    code: str,
    message: str,
    **extra: Any,
) -> dict[str, Any]:
    data: dict[str, Any] = {"code": code, "message": message}
    data.update({key: value for key, value in extra.items() if value is not None})
    return data


def _module_diagnostics(
    connection: sqlite3.Connection,
    module_key: str,
    *,
    constraint: str | None = None,
    seen: set[str] | None = None,
) -> list[dict[str, Any]]:
    visited = set() if seen is None else seen
    if module_key in visited:
        return []
    visited.add(module_key)
    module = get_module(connection, module_key)
    if module is None:
        return [
            diagnostic(
                "module_missing",
                f"Required module {module_key} is not installed",
                module_key=module_key,
                constraint=constraint,
            )
        ]
    package = get_package(connection, module["package_key"])
    if package is None or not package["enabled"]:
        return [
            diagnostic(
                "module_disabled",
                f"Required module {module_key} is disabled because package {module['package_key']} is unavailable",
                module_key=module_key,
                constraint=constraint,
                available=module["version"],
                package_key=module["package_key"],
            )
        ]
    if not module["enabled"]:
        return [
            diagnostic(
                "module_disabled",
                f"Required module {module_key} is disabled",
                module_key=module_key,
                constraint=constraint,
                available=module["version"],
                package_key=module["package_key"],
            )
        ]
    if constraint:
        try:
            compatible = satisfies(module["version"], constraint)
        except ManifestError:
            compatible = False
        if not compatible:
            return [
                diagnostic(
                    "module_incompatible",
                    f"Module {module_key} version {module['version']} does not satisfy {constraint}",
                    module_key=module_key,
                    constraint=constraint,
                    available=module["version"],
                    package_key=module["package_key"],
                )
            ]
    errors: list[dict[str, Any]] = []
    for dependency_key, dependency_constraint in dependency_map(
        connection, "module", module_key
    ).items():
        errors.extend(
            _module_diagnostics(
                connection,
                dependency_key,
                constraint=dependency_constraint,
                seen=visited,
            )
        )
    return errors


def requirements_diagnostics(
    connection: sqlite3.Connection,
    depends_on: Mapping[str, str],
) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    seen: set[str] = set()
    for dependency_key, constraint in depends_on.items():
        errors.extend(
            _module_diagnostics(
                connection,
                dependency_key,
                constraint=constraint,
                seen=seen,
            )
        )
    return errors


def definition_diagnostics(
    connection: sqlite3.Connection,
    definition_or_key: Mapping[str, Any] | str,
) -> list[dict[str, Any]]:
    definition = (
        get_app_definition(connection, definition_or_key)
        if isinstance(definition_or_key, str)
        else dict(definition_or_key)
    )
    if definition is None:
        return [diagnostic("definition_missing", "App definition not found")]
    errors: list[dict[str, Any]] = []
    package = get_package(connection, definition["package_key"])
    if package is None:
        errors.append(
            diagnostic(
                "package_missing",
                f"Package {definition['package_key']} is not installed",
                package_key=definition["package_key"],
            )
        )
    elif not package["enabled"]:
        errors.append(
            diagnostic(
                "package_disabled",
                f"Package {definition['package_key']} is disabled",
                package_key=definition["package_key"],
                available=package["version"],
            )
        )
    requirements = dependency_map(connection, "app_definition", definition["key"])
    seen: set[str] = set()
    for module_key, constraint in requirements.items():
        errors.extend(
            _module_diagnostics(
                connection,
                module_key,
                constraint=constraint,
                seen=seen,
            )
        )
    return errors


def app_definition_installable(
    connection: sqlite3.Connection,
    definition_key: str,
) -> tuple[bool, list[dict[str, Any]]]:
    diagnostics = definition_diagnostics(connection, definition_key)
    return not diagnostics, diagnostics


def catalog_definitions(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for definition in list_app_definitions(connection):
        diagnostics = definition_diagnostics(connection, definition)
        installed = connection.execute(
            "SELECT id FROM apps WHERE definition_key = ?",
            (definition["key"],),
        ).fetchone()
        items.append(
            {
                **definition,
                "installed": installed is not None,
                "installed_app_id": installed["id"] if installed is not None else None,
                "installable": not diagnostics and installed is None,
                "diagnostics": diagnostics,
            }
        )
    return items


def reverse_dependents(
    connection: sqlite3.Connection,
    dependency_key: str,
) -> list[dict[str, Any]]:
    module = get_module(connection, dependency_key)
    installed_version = module["version"] if module is not None else None
    dependents: list[dict[str, Any]] = []
    for edge in list_dependencies(connection, dependency_key=dependency_key):
        try:
            compatible = (
                satisfies(installed_version, edge["constraint"])
                if installed_version is not None
                else False
            )
        except ManifestError:
            compatible = False
        dependents.append(
            {
                "owner_kind": edge["owner_kind"],
                "owner_key": edge["owner_key"],
                "dependency_key": dependency_key,
                "constraint": edge["constraint"],
                "available": installed_version,
                "satisfied": compatible,
            }
        )
    return dependents


def update_diagnostics(
    connection: sqlite3.Connection,
    module_versions: Mapping[str, str],
) -> list[dict[str, Any]]:
    """Report dependents that would be violated by candidate module versions."""
    errors: list[dict[str, Any]] = []
    for dependency_key, candidate in sorted(module_versions.items()):
        for edge in list_dependencies(connection, dependency_key=dependency_key):
            try:
                compatible = satisfies(candidate, edge["constraint"])
            except ManifestError:
                compatible = False
            if not compatible:
                errors.append(
                    diagnostic(
                        "update_blocked",
                        f"{edge['owner_kind']} {edge['owner_key']} requires {dependency_key} {edge['constraint']}",
                        dependency_key=dependency_key,
                        owner_kind=edge["owner_kind"],
                        owner_key=edge["owner_key"],
                        constraint=edge["constraint"],
                        available=candidate,
                    )
                )
    return errors


def active_dependents(
    connection: sqlite3.Connection,
    dependency_key: str,
    *,
    exclude_owner: tuple[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Return enabled module or installed app records requiring a dependency."""
    active: list[dict[str, Any]] = []
    for edge in list_dependencies(connection, dependency_key=dependency_key):
        if exclude_owner == (edge["owner_kind"], edge["owner_key"]):
            continue
        if edge["owner_kind"] == "module":
            module = get_module(connection, edge["owner_key"])
            package = get_package(connection, module["package_key"]) if module else None
            if module and module["enabled"] and package and package["enabled"]:
                active.append(edge)
        elif edge["owner_kind"] == "app_definition":
            continue
        elif edge["owner_kind"] == "app":
            installed = connection.execute(
                "SELECT 1 FROM apps WHERE id = ?",
                (edge["owner_key"],),
            ).fetchone()
            if installed is not None:
                active.append(edge)
    return active


def active_context(connection: sqlite3.Connection, package_key: str) -> dict[str, Any]:
    package = get_package(connection, package_key)
    if package is None:
        return {"active": False, "reason": "package_missing"}
    if not package["enabled"]:
        return {"active": False, "reason": "package_disabled"}
    package_modules = [
        item for item in list_modules(connection) if item["package_key"] == package_key
    ]
    if package_modules:
        active = any(item["enabled"] for item in package_modules)
        return {"active": active, "reason": "" if active else "module_disabled"}
    definitions = [
        item for item in list_app_definitions(connection) if item["package_key"] == package_key
    ]
    if definitions:
        for definition in definitions:
            row = connection.execute(
                "SELECT 1 FROM apps WHERE definition_key = ? AND disabled_at IS NULL",
                (definition["key"],),
            ).fetchone()
            if row is not None:
                return {"active": True, "reason": ""}
        return {"active": False, "reason": "app_not_installed"}
    return {"active": False, "reason": "no_active_component"}


def installed_app_package_diagnostics(
    connection: sqlite3.Connection,
    app_id: str,
) -> list[dict[str, Any]]:
    from ..domain.apps import require_app

    app_row = require_app(connection, app_id)
    errors: list[dict[str, Any]] = []
    definition = get_app_definition(connection, str(app_row["definition_key"]))
    if definition is None:
        errors.append(
            diagnostic(
                "definition_missing",
                "Installed app definition is no longer in the catalog",
                definition_key=app_row["definition_key"],
            )
        )
    else:
        package = get_package(connection, definition["package_key"])
        if package is None:
            errors.append(
                diagnostic(
                    "package_missing",
                    f"Package {definition['package_key']} is not installed",
                    package_key=definition["package_key"],
                )
            )
        elif not package["enabled"]:
            errors.append(
                diagnostic(
                    "package_disabled",
                    f"Package {definition['package_key']} is disabled",
                    package_key=definition["package_key"],
                    available=package["version"],
                )
            )
    errors.extend(
        requirements_diagnostics(
            connection,
            app_module_constraints(connection, app_id, definition),
        )
    )
    return errors


def _safe_package_view(package: dict[str, Any] | None) -> dict[str, Any] | None:
    if package is None:
        return None
    keys = (
        "key",
        "name",
        "version",
        "description",
        "icon",
        "source",
        "distribution",
        "enabled",
    )
    return {key: package.get(key) for key in keys}


def app_package_report(connection: sqlite3.Connection, app_id: str) -> dict[str, Any]:
    from ..domain.apps import require_app

    app_row = require_app(connection, app_id)
    definition = get_app_definition(connection, str(app_row["definition_key"]))
    package = get_package(connection, definition["package_key"]) if definition else None
    constraints = app_module_constraints(connection, app_id, definition)
    modules: list[dict[str, Any]] = []
    reverse: list[dict[str, Any]] = []
    for module_key, constraint in sorted(constraints.items()):
        module = get_module(connection, module_key)
        try:
            compatible = satisfies(module["version"], constraint) if module is not None else False
        except ManifestError:
            compatible = False
        modules.append(
            {
                "key": module_key,
                "name": module["name"] if module else None,
                "version": module["version"] if module else None,
                "enabled": bool(module["enabled"]) if module else False,
                "package": _safe_package_view(
                    get_package(connection, module["package_key"]) if module else None
                ),
                "constraint": constraint,
                "satisfied": compatible,
            }
        )
        for dependent in reverse_dependents(connection, module_key):
            if dependent["owner_kind"] == "app" and dependent["owner_key"] != app_id:
                continue
            reverse.append({"module_key": module_key, **dependent})
    diagnostics = installed_app_package_diagnostics(connection, app_id)
    definition_payload = None
    if definition is not None:
        definition_payload = {
            "key": definition["key"],
            "name": definition["name"],
            "slug": definition["slug"],
            "installed_version": app_row["definition_version"] if "definition_version" in app_row.keys() else "",
            "catalog_version": definition["version"],
            "package": _safe_package_view(package),
        }
    return {
        "healthy": not diagnostics,
        "definition": definition_payload,
        "modules": modules,
        "reverse_dependents": reverse,
        "diagnostics": diagnostics,
    }
