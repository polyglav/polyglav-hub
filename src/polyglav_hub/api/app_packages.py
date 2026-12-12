from __future__ import annotations

from flask import Blueprint, Response, g

from ..auth import app_required
from ..db import get_db
from ..extensions.catalog import (
    dependency_map,
    get_app_definition,
    get_module,
    get_package,
)
from ..extensions.dependencies import (
    installed_app_package_diagnostics,
    reverse_dependents,
)
from ..extensions.manifest import ManifestError, satisfies
from .responses import success

app_packages_api = Blueprint("app_packages_api", __name__)


def _safe_package(package: dict | None) -> dict | None:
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


@app_packages_api.get("/api/v1/apps/<app_id>/packages")
@app_required("app.read")
def app_packages(app_id: str) -> tuple[Response, int]:
    connection = get_db()
    app_row = dict(g.app)
    definition = get_app_definition(connection, str(app_row["definition_key"]))
    package = get_package(connection, definition["package_key"]) if definition else None
    snapshot = dependency_map(connection, "app", app_id)
    modules: list[dict] = []
    reverse: list[dict] = []
    for module_key, constraint in sorted(snapshot.items()):
        module = get_module(connection, module_key)
        try:
            compatible = (
                satisfies(module["version"], constraint) if module is not None else False
            )
        except ManifestError:
            compatible = False
        modules.append(
            {
                "key": module_key,
                "name": module["name"] if module else None,
                "version": module["version"] if module else None,
                "enabled": bool(module["enabled"]) if module else False,
                "package": _safe_package(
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
            "installed_version": app_row.get("definition_version") or "",
            "catalog_version": definition["version"],
            "package": _safe_package(package),
        }
    return success(
        {
            "healthy": not diagnostics,
            "definition": definition_payload,
            "modules": modules,
            "reverse_dependents": reverse,
            "diagnostics": diagnostics,
        }
    )
