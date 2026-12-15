from __future__ import annotations

import json
import sqlite3
from typing import Any

from polyglav_hub.domain.apps import get_membership
from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.errors import ApiError

from .services import require_page


def sync_page_links(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
) -> None:
    connection.execute(
        "DELETE FROM page_links WHERE app_id = ? AND source_page_id = ?",
        (app_id, page_id),
    )
    rows = connection.execute(
        """
        SELECT id, properties_json FROM blocks
        WHERE app_id = ? AND container_type = 'pages.page' AND container_id = ?
          AND type = 'page_link' AND deleted_at IS NULL
        ORDER BY position ASC, rowid ASC
        """,
        (app_id, page_id),
    ).fetchall()
    now = now_iso()
    for row in rows:
        try:
            properties = json.loads(row["properties_json"])
        except (TypeError, ValueError):
            continue
        target_id = str(properties.get("page_id") or "")
        if not target_id:
            continue
        exists = connection.execute(
            "SELECT 1 FROM pages WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
            (target_id, app_id),
        ).fetchone()
        if exists:
            connection.execute(
                """
                INSERT INTO page_links
                    (id, app_id, source_page_id, target_page_id, source_block_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (new_id(), app_id, page_id, target_id, row["id"], now),
            )


def backlinks(
    connection: sqlite3.Connection,
    app_id: str,
    target_page_id: str,
) -> list[dict[str, Any]]:
    require_page(connection, app_id, target_page_id)
    rows = connection.execute(
        """
        SELECT page_links.source_page_id, page_links.source_block_id,
               pages.title, pages.icon
        FROM page_links
        JOIN pages ON pages.id = page_links.source_page_id
        WHERE page_links.app_id = ? AND page_links.target_page_id = ?
          AND pages.app_id = ? AND pages.deleted_at IS NULL
        ORDER BY pages.position ASC, page_links.created_at ASC, page_links.id ASC
        """,
        (app_id, target_page_id, app_id),
    ).fetchall()
    return [
        {
            "page_id": row["source_page_id"],
            "block_id": row["source_block_id"],
            "title": row["title"],
            "icon": row["icon"],
        }
        for row in rows
    ]


def validate_page_link(
    connection: sqlite3.Connection,
    app_id: str,
    properties: dict[str, Any],
) -> dict[str, Any]:
    target_id = str(properties.get("page_id") or "").strip()
    if not target_id:
        raise ApiError(
            "validation_error", "Page link requires a page_id", 422, {"field": "page_id"}
        )
    row = connection.execute(
        "SELECT id, title FROM pages WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (target_id, app_id),
    ).fetchone()
    if row is None:
        raise ApiError(
            "validation_error", "Linked page not found", 422, {"field": "page_id"}
        )
    return {"page_id": target_id}


def page_container_handler() -> dict[str, Any]:
    def exists(connection: sqlite3.Connection, app_id: str, page_id: str) -> bool:
        return (
            connection.execute(
                "SELECT 1 FROM pages WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
                (page_id, app_id),
            ).fetchone()
            is not None
        )

    def can_access(
        connection: sqlite3.Connection,
        app_id: str,
        page_id: str,
        user_id: str,
    ) -> bool:
        return get_membership(connection, app_id, user_id) is not None

    def changed(connection: sqlite3.Connection, app_id: str, page_id: str) -> None:
        sync_page_links(connection, app_id, page_id)
        from .indexing import index_page

        index_page(connection, app_id, page_id)

    return {
        "key": "pages.page",
        "label": "Page",
        "exists": exists,
        "can_access": can_access,
        "on_blocks_changed": changed,
    }


def rebuild_all_page_links(connection: sqlite3.Connection, app_id: str) -> None:
    connection.execute("DELETE FROM page_links WHERE app_id = ?", (app_id,))
    rows = connection.execute(
        """
        SELECT DISTINCT container_id FROM blocks
        WHERE app_id = ? AND container_type = 'pages.page' AND type = 'page_link'
          AND deleted_at IS NULL
        """,
        (app_id,),
    ).fetchall()
    for row in rows:
        sync_page_links(connection, app_id, str(row["container_id"]))
