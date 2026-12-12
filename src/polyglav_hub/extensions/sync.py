from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from .. import __version__
from ..db import transaction
from ..migrations import MigrationError, apply_package_migrations
from .catalog import (
    get_module,
    upsert_app_definition,
    upsert_module,
    upsert_package,
)
from .dependencies import update_diagnostics
from .discovery import discover_packages


def _migration_directory(package: dict[str, Any], root: Path) -> Path | None:
    raw = str(package.get("migrations") or "").strip()
    if not raw:
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = root / path
    return path


def sync_catalog(
    connection: sqlite3.Connection,
    directories: list[str] | tuple[str, ...] | None = None,
    *,
    kernel_version: str = __version__,
) -> dict[str, Any]:
    discovered = discover_packages(directories, kernel_version=kernel_version)
    errors = list(discovered.errors)
    synced_packages: list[str] = []
    migrations: dict[str, list[str]] = {}
    blocked_packages: set[str] = set()

    changed_versions: dict[str, str] = {}
    for discovered_package in discovered.packages:
        manifest = discovered_package.manifest
        for module in manifest["modules"]:
            existing_module = get_module(connection, module["key"])
            if existing_module is not None and existing_module["version"] != module["version"]:
                changed_versions[module["key"]] = module["version"]
    for item in update_diagnostics(connection, changed_versions):
        package_key = next(
            (
                manifest["key"]
                for package in discovered.packages
                for manifest in [package.manifest]
                if any(module["key"] == item["dependency_key"] for module in manifest["modules"])
            ),
            None,
        )
        if package_key is not None:
            blocked_packages.add(package_key)
        errors.append({**item, "package_key": package_key})

    for discovered_package in discovered.packages:
        manifest = discovered_package.manifest
        package_key = manifest["key"]
        if package_key in blocked_packages:
            continue
        migration_directory = _migration_directory(manifest, discovered_package.root)
        try:
            applied = apply_package_migrations(
                connection,
                f"package:{package_key}",
                migration_directory,
            )
        except (MigrationError, sqlite3.OperationalError) as error:
            errors.append(
                {
                    "code": "migration_error",
                    "package_key": package_key,
                    "path": str(migration_directory or ""),
                    "message": str(error),
                }
            )
            continue
        with transaction(connection):
            upsert_package(connection, manifest, str(discovered_package.manifest_path))
            for module in manifest["modules"]:
                upsert_module(connection, module)
            for definition in manifest["apps"]:
                upsert_app_definition(connection, definition)
        synced_packages.append(package_key)
        if applied:
            migrations[package_key] = applied

    return {
        "packages": synced_packages,
        "modules": sum(
            1
            for package in discovered.packages
            if package.manifest["key"] in synced_packages
            for _module in package.manifest["modules"]
        ),
        "app_definitions": sum(
            1
            for package in discovered.packages
            if package.manifest["key"] in synced_packages
            for _definition in package.manifest["apps"]
        ),
        "migrations": migrations,
        "errors": errors,
    }
