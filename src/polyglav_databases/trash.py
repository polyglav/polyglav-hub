from __future__ import annotations

import sqlite3
from typing import Any

from polyglav_hub.domain.clock import now_iso
from polyglav_hub.domain.trash import add_trash_entry
from polyglav_hub.errors import ApiError

from . import services

RECORD_ENTITY = "databases.record"
DATABASE_ENTITY = "databases.database"


def _clear_record_history_links(connection: sqlite3.Connection, app_id: str, record_id: str) -> None:
    comment_ids = [
        str(row["id"])
        for row in connection.execute(
            """
            SELECT id FROM comments
            WHERE app_id = ? AND target_type = ? AND target_id = ?
            """,
            (app_id, RECORD_ENTITY, record_id),
        ).fetchall()
    ]
    if comment_ids:
        placeholders = ",".join("?" for _ in comment_ids)
        connection.execute(
            f"DELETE FROM comment_attachments WHERE comment_id IN ({placeholders})",
            comment_ids,
        )
        connection.execute(
            f"DELETE FROM comment_mentions WHERE comment_id IN ({placeholders})",
            comment_ids,
        )
        connection.execute(
            f"DELETE FROM comments WHERE id IN ({placeholders})", comment_ids
        )
    connection.execute(
        "DELETE FROM revisions WHERE app_id = ? AND target_type = ? AND target_id = ?",
        (app_id, RECORD_ENTITY, record_id),
    )


def delete_record(
    connection: sqlite3.Connection,
    app_id: str,
    record_id: str,
    actor_id: str,
) -> dict[str, Any]:
    row = services.require_record(connection, app_id, record_id)
    services.require_database(connection, app_id, str(row["database_id"]))
    now = now_iso()
    connection.execute(
        """
        UPDATE database_records SET deleted_at = ?, deleted_by = ?, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (now, actor_id, now, record_id, app_id),
    )
    entry = add_trash_entry(
        connection,
        app_id,
        RECORD_ENTITY,
        record_id,
        str(row["title"]),
        actor_id,
        payload={"database_id": str(row["database_id"]), "deleted_at": now},
    )
    from .indexing import remove_record_document

    remove_record_document(connection, app_id, record_id)
    return entry


def restore_record_trash(connection: sqlite3.Connection, entry: dict[str, Any]) -> None:
    app_id = str(entry["app_id"])
    record_id = str(entry["entity_id"])
    row = services.get_record_row(connection, app_id, record_id, include_deleted=True)
    if row is None:
        return
    services.require_database(connection, app_id, str(row["database_id"]))
    now = now_iso()
    connection.execute(
        """
        UPDATE database_records SET deleted_at = NULL, deleted_by = NULL, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (now, record_id, app_id),
    )
    from .indexing import index_record

    index_record(connection, app_id, record_id)


def purge_record_trash(connection: sqlite3.Connection, entry: dict[str, Any]) -> None:
    app_id = str(entry["app_id"])
    record_id = str(entry["entity_id"])
    _clear_record_history_links(connection, app_id, record_id)
    connection.execute(
        "DELETE FROM database_relations WHERE app_id = ? AND (record_id = ? OR target_record_id = ?)",
        (app_id, record_id, record_id),
    )
    connection.execute(
        "DELETE FROM database_page_references WHERE app_id = ? AND record_id = ?",
        (app_id, record_id),
    )
    connection.execute(
        "DELETE FROM database_records WHERE app_id = ? AND id = ?",
        (app_id, record_id),
    )
    from .indexing import remove_record_document

    remove_record_document(connection, app_id, record_id)


def delete_database(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    actor_id: str,
) -> dict[str, Any]:
    row = services.require_database(connection, app_id, database_id)
    record_ids = [
        str(item["id"])
        for item in connection.execute(
            """
            SELECT id FROM database_records
            WHERE app_id = ? AND database_id = ? AND deleted_at IS NULL
            """,
            (app_id, database_id),
        ).fetchall()
    ]
    now = now_iso()
    connection.execute(
        """
        UPDATE databases SET deleted_at = ?, deleted_by = ?, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (now, actor_id, now, database_id, app_id),
    )
    if record_ids:
        placeholders = ",".join("?" for _ in record_ids)
        connection.execute(
            f"""
            UPDATE database_records SET deleted_at = ?, deleted_by = ?, updated_at = ?
            WHERE app_id = ? AND id IN ({placeholders}) AND deleted_at IS NULL
            """,
            (now, actor_id, now, app_id, *record_ids),
        )
    entry = add_trash_entry(
        connection,
        app_id,
        DATABASE_ENTITY,
        database_id,
        str(row["title"]),
        actor_id,
        payload={"record_ids": record_ids, "deleted_at": now},
    )
    from .indexing import remove_database_documents

    remove_database_documents(connection, app_id, database_id)
    return entry


def restore_database_trash(connection: sqlite3.Connection, entry: dict[str, Any]) -> None:
    app_id = str(entry["app_id"])
    database_id = str(entry["entity_id"])
    payload = entry.get("payload") or {}
    record_ids = [str(item) for item in payload.get("record_ids") or []]
    now = now_iso()
    row = services.get_database(connection, app_id, database_id, include_deleted=True)
    if row is None:
        return
    connection.execute(
        """
        UPDATE databases SET deleted_at = NULL, deleted_by = NULL, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (now, database_id, app_id),
    )
    if record_ids:
        placeholders = ",".join("?" for _ in record_ids)
        connection.execute(
            f"""
            UPDATE database_records SET deleted_at = NULL, deleted_by = NULL, updated_at = ?
            WHERE app_id = ? AND id IN ({placeholders}) AND deleted_at = ?
            """,
            (now, app_id, *record_ids, str(payload.get("deleted_at") or "")),
        )
    from .indexing import reindex_database

    reindex_database(connection, app_id, database_id)


def purge_database_trash(connection: sqlite3.Connection, entry: dict[str, Any]) -> None:
    app_id = str(entry["app_id"])
    database_id = str(entry["entity_id"])
    record_ids = [
        str(item["id"])
        for item in connection.execute(
            "SELECT id FROM database_records WHERE app_id = ? AND database_id = ?",
            (app_id, database_id),
        ).fetchall()
    ]
    for record_id in record_ids:
        _clear_record_history_links(connection, app_id, record_id)
        connection.execute(
            "DELETE FROM database_relations WHERE app_id = ? AND (record_id = ? OR target_record_id = ?)",
            (app_id, record_id, record_id),
        )
        connection.execute(
            "DELETE FROM database_page_references WHERE app_id = ? AND record_id = ?",
            (app_id, record_id),
        )
        from .indexing import remove_record_document

        remove_record_document(connection, app_id, record_id)
    connection.execute(
        "DELETE FROM database_relations WHERE app_id = ? AND database_id = ?",
        (app_id, database_id),
    )
    connection.execute(
        "DELETE FROM database_page_references WHERE app_id = ? AND database_id = ?",
        (app_id, database_id),
    )
    connection.execute(
        "DELETE FROM database_records WHERE app_id = ? AND database_id = ?",
        (app_id, database_id),
    )
    connection.execute(
        "DELETE FROM database_views WHERE app_id = ? AND database_id = ?",
        (app_id, database_id),
    )
    connection.execute(
        "DELETE FROM database_attributes WHERE app_id = ? AND database_id = ?",
        (app_id, database_id),
    )
    connection.execute(
        "DELETE FROM databases WHERE app_id = ? AND id = ?",
        (app_id, database_id),
    )
    from .indexing import remove_database_document

    remove_database_document(connection, app_id, database_id)


def record_trash_handler() -> dict[str, Any]:
    return {
        "key": RECORD_ENTITY,
        "restore": restore_record_trash,
        "purge": purge_record_trash,
    }


def database_trash_handler() -> dict[str, Any]:
    return {
        "key": DATABASE_ENTITY,
        "restore": restore_database_trash,
        "purge": purge_database_trash,
    }
