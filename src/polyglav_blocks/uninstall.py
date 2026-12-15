from __future__ import annotations

import sqlite3


def cleanup(connection: sqlite3.Connection, app_id: str) -> None:
    connection.execute("DELETE FROM blocks WHERE app_id = ?", (app_id,))


def uninstall_handler() -> dict:
    return {"key": "blocks.cleanup", "cleanup": cleanup}
