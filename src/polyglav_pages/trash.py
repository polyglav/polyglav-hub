from __future__ import annotations

import sqlite3
from typing import Any

from polyglav_hub.domain.clock import now_iso
from polyglav_hub.domain.trash import add_trash_entry

from .links import rebuild_all_page_links
from .services import descendants, require_page

TRASH_ENTITY = "pages.page"


def delete_page(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    actor_id: str,
) -> dict[str, Any]:
    row = require_page(connection, app_id, page_id)
    page_ids = descendants(connection, app_id, page_id)
    now = now_iso()
    placeholders = ",".join("?" for _ in page_ids)
    connection.execute(
        f"""
        UPDATE pages SET deleted_at = ?, deleted_by = ?, updated_at = ?
        WHERE app_id = ? AND id IN ({placeholders}) AND deleted_at IS NULL
        """,
        (now, actor_id, now, app_id, *page_ids),
    )
    connection.execute(
        f"""
        UPDATE blocks SET deleted_at = ?, deleted_by = ?, updated_at = ?
        WHERE app_id = ? AND container_type = 'pages.page'
          AND container_id IN ({placeholders}) AND deleted_at IS NULL
        """,
        (now, actor_id, now, app_id, *page_ids),
    )
    rebuild_all_page_links(connection, app_id)
    from .indexing import reindex_pages

    reindex_pages(connection, app_id)
    entry = add_trash_entry(
        connection,
        app_id,
        TRASH_ENTITY,
        page_id,
        str(row["title"]),
        actor_id,
        payload={"page_ids": page_ids, "deleted_at": now},
    )
    return entry


def restore_page_trash(connection: sqlite3.Connection, entry: dict[str, Any]) -> None:
    app_id = str(entry["app_id"])
    payload = entry.get("payload") or {}
    page_ids = [str(item) for item in payload.get("page_ids") or []]
    if not page_ids:
        page_ids = [str(entry["entity_id"])]
    deleted_at = str(payload.get("deleted_at") or entry.get("deleted_at") or "")
    placeholders = ",".join("?" for _ in page_ids)
    connection.execute(
        f"""
        UPDATE pages SET deleted_at = NULL, deleted_by = NULL, updated_at = ?
        WHERE app_id = ? AND id IN ({placeholders})
        """,
        (now_iso(), app_id, *page_ids),
    )
    if deleted_at:
        connection.execute(
            f"""
            UPDATE blocks SET deleted_at = NULL, deleted_by = NULL, updated_at = ?
            WHERE app_id = ? AND container_type = 'pages.page'
              AND container_id IN ({placeholders}) AND deleted_at = ?
            """,
            (now_iso(), app_id, *page_ids, deleted_at),
        )
    rebuild_all_page_links(connection, app_id)
    from .indexing import reindex_pages

    reindex_pages(connection, app_id)


def purge_page_trash(connection: sqlite3.Connection, entry: dict[str, Any]) -> None:
    app_id = str(entry["app_id"])
    payload = entry.get("payload") or {}
    page_ids = [str(item) for item in payload.get("page_ids") or []]
    if not page_ids:
        page_ids = [str(entry["entity_id"])]
    placeholders = ",".join("?" for _ in page_ids)
    connection.execute(
        f"""
        DELETE FROM page_links WHERE app_id = ? AND
            (source_page_id IN ({placeholders}) OR target_page_id IN ({placeholders}))
        """,
        (app_id, *page_ids, *page_ids),
    )
    connection.execute(
        f"""
        DELETE FROM blocks WHERE app_id = ? AND container_type = 'pages.page'
          AND container_id IN ({placeholders})
        """,
        (app_id, *page_ids),
    )
    connection.execute(
        f"DELETE FROM pages WHERE app_id = ? AND id IN ({placeholders})",
        (app_id, *page_ids),
    )
    rebuild_all_page_links(connection, app_id)
    from .indexing import reindex_pages

    reindex_pages(connection, app_id)


def page_trash_handler() -> dict[str, Any]:
    return {
        "key": TRASH_ENTITY,
        "restore": restore_page_trash,
        "purge": purge_page_trash,
    }
