from __future__ import annotations

import sqlite3
from typing import Any

from .apps import require_app
from .clock import now_iso
from .users import require_user


def is_app_visible(connection: sqlite3.Connection, app_id: str, user_id: str) -> bool:
    row = connection.execute(
        "SELECT visible FROM app_visibility WHERE app_id = ? AND user_id = ?",
        (app_id, user_id),
    ).fetchone()
    return True if row is None else bool(row["visible"])


def set_app_visibility(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    visible: bool,
    *,
    actor_id: str | None = None,
) -> dict[str, Any]:
    require_app(connection, app_id)
    require_user(connection, user_id)
    if not isinstance(visible, bool):
        raise ValueError("visible must be a boolean")
    now = now_iso()
    connection.execute(
        """
        INSERT INTO app_visibility (app_id, user_id, visible, updated_by, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(app_id, user_id) DO UPDATE SET
            visible = excluded.visible,
            updated_by = excluded.updated_by,
            updated_at = excluded.updated_at
        """,
        (app_id, user_id, 1 if visible else 0, actor_id, now),
    )
    return {"app_id": app_id, "user_id": user_id, "visible": visible}
