from __future__ import annotations

import sqlite3

from polyglav_hub.extensions.catalog import dependency_map, replace_dependencies


def declare_app_modules(
    connection: sqlite3.Connection,
    app_id: str,
    module_keys: list[str] | tuple[str, ...],
) -> None:
    """Test helper declaring module dependencies on an installed app instance."""
    dependencies = dependency_map(connection, "app", app_id)
    for key in module_keys:
        dependencies.setdefault(key, ">=0.1.0")
    replace_dependencies(connection, "app", app_id, dependencies)
