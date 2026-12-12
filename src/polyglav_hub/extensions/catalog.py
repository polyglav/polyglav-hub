from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from typing import Any

from ..domain.clock import now_iso
from ..errors import ApiError


def _json_dict(raw: str | None) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def package_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "key": row["key"],
        "name": row["name"],
        "version": row["version"],
        "api_version": int(row["api_version"]),
        "kernel_version": row["kernel_version"],
        "description": row["description"],
        "icon": row["icon"],
        "entry": row["entry"],
        "migrations_path": row["migrations_path"],
        "manifest_path": row["manifest_path"],
        "source": row["source"],
        "distribution": row["distribution"],
        "enabled": bool(row["enabled"]),
        "discovered_at": row["discovered_at"],
        "updated_at": row["updated_at"],
    }


def module_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    manifest = _json_dict(row["manifest_json"])
    return {
        "key": row["key"],
        "package_key": row["package_key"],
        "name": row["name"],
        "version": row["version"],
        "description": row["description"],
        "enabled": bool(row["enabled"]),
        "capabilities": manifest.get("capabilities", []),
        "depends_on": manifest.get("depends_on", {}),
        "settings": manifest.get("settings", {}),
        "manifest": manifest,
        "discovered_at": row["discovered_at"],
        "updated_at": row["updated_at"],
    }


def app_definition_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    manifest = _json_dict(row["manifest_json"])
    return {
        "key": row["key"],
        "package_key": row["package_key"],
        "name": row["name"],
        "slug": row["slug"],
        "version": row["version"],
        "description": row["description"],
        "icon": row["icon"],
        "join_policy": row["join_policy"],
        "depends_on": manifest.get("depends_on", {}),
        "permissions": manifest.get("permissions", []),
        "settings": manifest.get("settings", {}),
        "nav": manifest.get("nav", []),
        "manifest": manifest,
        "discovered_at": row["discovered_at"],
        "updated_at": row["updated_at"],
    }


def dependency_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "owner_kind": row["owner_kind"],
        "owner_key": row["owner_key"],
        "dependency_key": row["dependency_key"],
        "constraint": row["version_constraint"],
        "updated_at": row["updated_at"],
    }


def get_package(connection: sqlite3.Connection, key: str) -> dict[str, Any] | None:
    return package_dict(connection.execute("SELECT * FROM packages WHERE key = ?", (key,)).fetchone())


def require_package(connection: sqlite3.Connection, key: str) -> dict[str, Any]:
    package = get_package(connection, key)
    if package is None:
        raise ApiError("not_found", "Package not found", 404)
    return package


def get_module(connection: sqlite3.Connection, key: str) -> dict[str, Any] | None:
    return module_dict(connection.execute("SELECT * FROM modules WHERE key = ?", (key,)).fetchone())


def require_module(connection: sqlite3.Connection, key: str) -> dict[str, Any]:
    module = get_module(connection, key)
    if module is None:
        raise ApiError("not_found", "Module not found", 404)
    return module


def get_app_definition(connection: sqlite3.Connection, key: str) -> dict[str, Any] | None:
    return app_definition_dict(
        connection.execute(
            "SELECT * FROM app_definitions WHERE key = ?",
            (key,),
        ).fetchone()
    )


def require_app_definition(connection: sqlite3.Connection, key: str) -> dict[str, Any]:
    definition = get_app_definition(connection, key)
    if definition is None:
        raise ApiError("not_found", "App definition not found", 404)
    return definition


def get_app_definition_by_slug(connection: sqlite3.Connection, slug: str) -> dict[str, Any] | None:
    return app_definition_dict(
        connection.execute(
            "SELECT * FROM app_definitions WHERE slug = ?",
            (slug,),
        ).fetchone()
    )


def list_packages(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = connection.execute("SELECT * FROM packages ORDER BY key").fetchall()
    return [package_dict(row) or {} for row in rows]


def list_modules(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = connection.execute("SELECT * FROM modules ORDER BY key").fetchall()
    return [module_dict(row) or {} for row in rows]


def list_app_definitions(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = connection.execute("SELECT * FROM app_definitions ORDER BY key").fetchall()
    return [app_definition_dict(row) or {} for row in rows]


def list_dependencies(
    connection: sqlite3.Connection,
    *,
    owner_kind: str | None = None,
    owner_key: str | None = None,
    dependency_key: str | None = None,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    for column, value in (
        ("owner_kind", owner_kind),
        ("owner_key", owner_key),
        ("dependency_key", dependency_key),
    ):
        if value is not None:
            clauses.append(f"{column} = ?")
            params.append(value)
    query = "SELECT * FROM extension_dependencies"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY owner_kind, owner_key, dependency_key"
    rows = connection.execute(query, params).fetchall()
    return [dependency_dict(row) for row in rows]


def dependency_map(
    connection: sqlite3.Connection,
    owner_kind: str,
    owner_key: str,
) -> dict[str, str]:
    return {
        item["dependency_key"]: item["constraint"]
        for item in list_dependencies(
            connection,
            owner_kind=owner_kind,
            owner_key=owner_key,
        )
    }


def replace_dependencies(
    connection: sqlite3.Connection,
    owner_kind: str,
    owner_key: str,
    depends_on: Mapping[str, str],
) -> None:
    if owner_kind not in {"module", "app_definition", "app"}:
        raise ValueError(f"Unknown dependency owner kind: {owner_kind}")
    now = now_iso()
    connection.execute(
        "DELETE FROM extension_dependencies WHERE owner_kind = ? AND owner_key = ?",
        (owner_kind, owner_key),
    )
    for dependency_key, constraint in sorted(depends_on.items()):
        connection.execute(
            """
            INSERT INTO extension_dependencies
                (owner_kind, owner_key, dependency_key, version_constraint, updated_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (owner_kind, owner_key, str(dependency_key), str(constraint), now),
        )


def upsert_package(
    connection: sqlite3.Connection,
    manifest: Mapping[str, Any],
    manifest_path: str,
) -> None:
    now = now_iso()
    connection.execute(
        """
        INSERT INTO packages
            (key, name, version, api_version, kernel_version, description, icon,
             entry, migrations_path, manifest_path, source, distribution,
             enabled, discovered_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            name = excluded.name,
            version = excluded.version,
            api_version = excluded.api_version,
            kernel_version = excluded.kernel_version,
            description = excluded.description,
            icon = excluded.icon,
            entry = excluded.entry,
            migrations_path = excluded.migrations_path,
            manifest_path = excluded.manifest_path,
            source = excluded.source,
            distribution = excluded.distribution,
            updated_at = excluded.updated_at
        """,
        (
            manifest["key"],
            manifest["name"],
            manifest["version"],
            manifest["api_version"],
            manifest["kernel_version"],
            manifest["description"],
            manifest["icon"],
            manifest["entry"],
            manifest["migrations"],
            manifest_path,
            manifest.get("source") or "distribution",
            manifest.get("distribution") or "",
            now,
            now,
        ),
    )


def upsert_module(connection: sqlite3.Connection, module: Mapping[str, Any]) -> None:
    now = now_iso()
    connection.execute(
        """
        INSERT INTO modules
            (key, package_key, name, version, description, enabled,
             manifest_json, discovered_at, updated_at)
        VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            package_key = excluded.package_key,
            name = excluded.name,
            version = excluded.version,
            description = excluded.description,
            manifest_json = excluded.manifest_json,
            updated_at = excluded.updated_at
        """,
        (
            module["key"],
            module["package_key"],
            module["name"],
            module["version"],
            module["description"],
            json.dumps(dict(module), sort_keys=True),
            now,
            now,
        ),
    )
    replace_dependencies(
        connection,
        "module",
        str(module["key"]),
        module.get("depends_on") or {},
    )


def upsert_app_definition(
    connection: sqlite3.Connection,
    definition: Mapping[str, Any],
) -> None:
    now = now_iso()
    connection.execute(
        """
        INSERT INTO app_definitions
            (key, package_key, name, slug, version, description, icon,
             join_policy, manifest_json, discovered_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            package_key = excluded.package_key,
            name = excluded.name,
            slug = excluded.slug,
            version = excluded.version,
            description = excluded.description,
            icon = excluded.icon,
            join_policy = excluded.join_policy,
            manifest_json = excluded.manifest_json,
            updated_at = excluded.updated_at
        """,
        (
            definition["key"],
            definition["package_key"],
            definition["name"],
            definition["slug"],
            definition["version"],
            definition["description"],
            definition["icon"],
            definition["join_policy"],
            json.dumps(dict(definition), sort_keys=True),
            now,
            now,
        ),
    )
    replace_dependencies(
        connection,
        "app_definition",
        str(definition["key"]),
        definition.get("depends_on") or {},
    )
