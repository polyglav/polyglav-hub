from __future__ import annotations

import sqlite3


def cleanup(connection: sqlite3.Connection, app_id: str) -> None:
    for table in (
        "database_page_references",
        "database_relations",
        "database_records",
        "database_views",
        "database_attributes",
        "databases",
    ):
        connection.execute(f"DELETE FROM {table} WHERE app_id = ?", (app_id,))


def uninstall_handler() -> dict:
    return {"key": "databases.cleanup", "cleanup": cleanup}
