from __future__ import annotations

import json
import sqlite3
from typing import Any

from polyglav_hub.domain.search import index_document, remove_document

DATABASE_SOURCE = "database"
RECORD_SOURCE = "database_record"


def _json_object(raw: Any) -> dict[str, Any]:
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _app_slug(connection: sqlite3.Connection, app_id: str) -> str:
    row = connection.execute(
        "SELECT slug FROM apps WHERE id = ? AND disabled_at IS NULL", (app_id,)
    ).fetchone()
    return str(row["slug"]) if row is not None else ""


def _database_document(
    connection: sqlite3.Connection,
    app_id: str,
    row: sqlite3.Row,
    slug: str,
) -> dict[str, Any]:
    attr_names = [
        str(item["name"])
        for item in connection.execute(
            "SELECT name FROM database_attributes WHERE app_id = ? AND database_id = ? ORDER BY position",
            (app_id, row["id"]),
        ).fetchall()
    ]
    return {
        "source_type": DATABASE_SOURCE,
        "source_id": str(row["id"]),
        "title": str(row["title"]),
        "body": " ".join([str(row["description"] or ""), *attr_names]).strip(),
        "url": f"/a/{slug}/databases/{row['id']}",
    }


def _record_document(
    connection: sqlite3.Connection,
    app_id: str,
    row: sqlite3.Row,
    slug: str,
) -> dict[str, Any] | None:
    database = connection.execute(
        "SELECT * FROM databases WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (row["database_id"], app_id),
    ).fetchone()
    if database is None:
        return None
    attrs = connection.execute(
        "SELECT id, key, type, name FROM database_attributes WHERE app_id = ? AND database_id = ?",
        (app_id, row["database_id"]),
    ).fetchall()
    attr_key = {str(item["id"]): str(item["key"]) for item in attrs}
    attr_type = {str(item["key"]): str(item["type"]) for item in attrs}
    scalar = _json_object(row["values_json"])
    parts = [str(database["title"]), str(row["title"])]
    for key, value in scalar.items():
        if attr_type.get(str(key)) == "page_reference":
            continue
        if isinstance(value, list):
            parts.extend(str(item) for item in value)
        elif value is not None:
            parts.append(str(value))
    relation_ids = [
        str(item["target_record_id"])
        for item in connection.execute(
            "SELECT target_record_id FROM database_relations WHERE app_id = ? AND record_id = ?",
            (app_id, row["id"]),
        ).fetchall()
    ]
    if relation_ids:
        placeholders = ",".join("?" for _ in relation_ids)
        for target in connection.execute(
            f"""
            SELECT title FROM database_records
            WHERE app_id = ? AND id IN ({placeholders}) AND deleted_at IS NULL
            """,
            (app_id, *relation_ids),
        ).fetchall():
            parts.append(str(target["title"]))
    return {
        "source_type": RECORD_SOURCE,
        "source_id": str(row["id"]),
        "title": str(row["title"]),
        "body": " ".join(part for part in parts if part),
        "url": f"/a/{slug}/databases/{row['database_id']}/records/{row['id']}",
    }


def index_database(connection: sqlite3.Connection, app_id: str, database_id: str) -> None:
    row = connection.execute(
        "SELECT * FROM databases WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (database_id, app_id),
    ).fetchone()
    slug = _app_slug(connection, app_id)
    if row is None or not slug:
        remove_document(connection, app_id, DATABASE_SOURCE, database_id)
        return
    doc = _database_document(connection, app_id, row, slug)
    index_document(
        connection, app_id, doc["source_type"], doc["source_id"],
        doc["title"], doc["body"], doc["url"],
    )


def remove_database_document(
    connection: sqlite3.Connection, app_id: str, database_id: str
) -> None:
    remove_document(connection, app_id, DATABASE_SOURCE, database_id)


def index_record(connection: sqlite3.Connection, app_id: str, record_id: str) -> None:
    row = connection.execute(
        "SELECT * FROM database_records WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (record_id, app_id),
    ).fetchone()
    slug = _app_slug(connection, app_id)
    if row is None or not slug:
        remove_record_document(connection, app_id, record_id)
        return
    doc = _record_document(connection, app_id, row, slug)
    if doc is None:
        remove_record_document(connection, app_id, record_id)
        return
    index_document(
        connection, app_id, doc["source_type"], doc["source_id"],
        doc["title"], doc["body"], doc["url"],
    )


def remove_record_document(
    connection: sqlite3.Connection, app_id: str, record_id: str
) -> None:
    remove_document(connection, app_id, RECORD_SOURCE, record_id)


def remove_database_documents(
    connection: sqlite3.Connection, app_id: str, database_id: str
) -> None:
    remove_database_document(connection, app_id, database_id)
    rows = connection.execute(
        "SELECT id FROM database_records WHERE app_id = ? AND database_id = ?",
        (app_id, database_id),
    ).fetchall()
    for row in rows:
        remove_record_document(connection, app_id, str(row["id"]))


def reindex_database(connection: sqlite3.Connection, app_id: str, database_id: str) -> None:
    index_database(connection, app_id, database_id)
    rows = connection.execute(
        "SELECT id, deleted_at FROM database_records WHERE app_id = ? AND database_id = ?",
        (app_id, database_id),
    ).fetchall()
    for row in rows:
        if row["deleted_at"] is None:
            index_record(connection, app_id, str(row["id"]))
        else:
            remove_record_document(connection, app_id, str(row["id"]))


def collect_documents(connection: sqlite3.Connection, app_id: str) -> list[dict[str, Any]]:
    slug = _app_slug(connection, app_id)
    if not slug:
        return []
    documents: list[dict[str, Any]] = []
    for database in connection.execute(
        "SELECT * FROM databases WHERE app_id = ? AND deleted_at IS NULL ORDER BY created_at ASC, rowid ASC",
        (app_id,),
    ).fetchall():
        documents.append(_database_document(connection, app_id, database, slug))
        for record in connection.execute(
            """
            SELECT * FROM database_records
            WHERE app_id = ? AND database_id = ? AND deleted_at IS NULL
            ORDER BY created_at ASC, rowid ASC
            """,
            (app_id, database["id"]),
        ).fetchall():
            doc = _record_document(connection, app_id, record, slug)
            if doc is not None:
                documents.append(doc)
    return documents
