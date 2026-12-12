from __future__ import annotations

import importlib
import importlib.util
import sqlite3
import sys
from pathlib import Path
from typing import Any

from .catalog import list_packages
from .context import ExtensionContext, ExtensionRegistry
from .manifest import ManifestError


def _entry_callable(package: dict[str, Any]) -> Any:
    entry = str(package.get("entry") or "").strip()
    if ":" not in entry:
        raise ManifestError(f"Invalid package entry: {entry}")
    module_ref, function_name = entry.split(":", 1)
    if not module_ref or not function_name:
        raise ManifestError(f"Invalid package entry: {entry}")
    root = Path(str(package["manifest_path"])).parent.resolve()
    module_path = Path(module_ref)
    if module_path.suffix == ".py" or "/" in module_ref or "\\" in module_ref:
        if module_path.is_absolute() or ".." in module_path.parts:
            raise ManifestError(f"Unsafe package entry path: {module_ref}")
        entry_path = (root / module_path).resolve()
        if root not in entry_path.parents or not entry_path.is_file():
            raise ManifestError(f"Entry module not found: {entry_path}")
        module_name = f"_polyglav_hub_package_{str(package['key']).replace('-', '_')}"
        spec = importlib.util.spec_from_file_location(module_name, entry_path)
        if spec is None or spec.loader is None:
            raise ManifestError(f"Cannot load entry module: {entry_path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(module_name, None)
            raise
    else:
        module = importlib.import_module(module_ref)
    register = getattr(module, function_name, None)
    if not callable(register):
        raise ManifestError(f"Entry function not found: {entry}")
    return register


def load_package_entry(
    registry: ExtensionRegistry,
    package: dict[str, Any],
) -> ExtensionContext:
    package_key = str(package["key"])
    context = ExtensionContext(registry, package_key)
    if package_key in registry.loaded_entries:
        return context
    try:
        register = _entry_callable(package)
        register(context)
    except Exception:
        registry.clear_package(package_key)
        raise
    registry.loaded_entries.add(package_key)
    return context


def package_is_active(connection: sqlite3.Connection, package_key: str) -> bool:
    from .catalog import get_package
    from .dependencies import active_context

    package = get_package(connection, package_key)
    if package is None or not package["enabled"]:
        return False
    state = active_context(connection, package_key)
    return state["active"]


def load_extensions(app: Any) -> None:
    from flask import has_app_context

    from ..db import connect, get_db

    registry: ExtensionRegistry = app.extensions["extensions"]
    owns_connection = not has_app_context()
    connection = connect(app.config["DATABASE"]) if owns_connection else get_db()
    try:
        packages = list_packages(connection)
    except sqlite3.Error as error:
        registry.errors.append({"package_key": "", "message": f"Cannot read packages: {error}"})
        return
    try:
        for package in packages:
            if not package["enabled"]:
                registry.clear_package(package["key"])
                continue
            if package["key"] in registry.loaded_entries:
                continue
            try:
                load_package_entry(registry, package)
            except Exception as error:  # noqa: BLE001 - isolate trusted package loading
                registry.errors.append(
                    {"package_key": package["key"], "message": str(error)}
                )
    finally:
        if owns_connection:
            connection.close()
    for name, value in registry.template_globals.items():
        app.jinja_env.globals[name] = value
    for name, function in registry.template_filters.items():
        app.jinja_env.filters[name] = function
    for entry in registry.blueprints:
        blueprint = entry["blueprint"]
        if blueprint.name not in app.blueprints:
            app.register_blueprint(blueprint, url_prefix=entry.get("prefix") or None)
    if not getattr(registry, "_guard_installed", False):
        from flask import request
        from werkzeug.exceptions import Forbidden, NotFound, Unauthorized

        @app.before_request
        def guard_package_routes():
            endpoint = request.endpoint
            if not endpoint:
                return
            blueprint_name = endpoint.split(".", 1)[0]
            package_key = registry.blueprint_packages.get(blueprint_name)
            if not package_key:
                return
            try:
                connection = get_db()
                if not package_is_active(connection, package_key):
                    raise NotFound()
                from .catalog import get_app_definition, get_package
                package = get_package(connection, package_key)
                definitions = connection.execute(
                    "SELECT key FROM app_definitions WHERE package_key = ?",
                    (package_key,),
                ).fetchall()
                if not definitions:
                    return
                # App-package blueprints are always tenant-scoped. They must resolve
                # an installed app from the route and check membership.
                from ..auth import current_user
                from ..domain.apps import get_app, get_app_by_slug
                from ..domain.permissions import app_access
                from ..errors import ApiError

                view_args = request.view_args or {}
                app_row = None
                if view_args.get("app_id"):
                    app_row = get_app(connection, str(view_args["app_id"]))
                elif view_args.get("slug"):
                    app_row = get_app_by_slug(connection, str(view_args["slug"]))
                if app_row is None:
                    raise NotFound()
                definition = get_app_definition(connection, str(app_row["definition_key"]))
                if definition is None or definition["package_key"] != package_key:
                    raise NotFound()
                user = current_user()
                if user is None:
                    raise Unauthorized()
                try:
                    app_access(connection, app_row["id"], user["id"], "app.read")
                except ApiError as error:
                    if error.status == 404:
                        raise NotFound() from error
                    raise Forbidden() from error
            except sqlite3.Error:
                return

        registry._guard_installed = True
