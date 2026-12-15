from __future__ import annotations

import json
import sqlite3
from typing import Any

from polyglav_hub.domain.search import index_document, remove_document

SOURCE_TYPE = "page"


def _body(connection: sqlite3.Connection, app_id: str, page_id: str) -> str:
    rows = connection.execute(
        """
        SELECT type, text, properties_json FROM blocks
        WHERE app_id = ? AND container_type = 'pages.page' AND container_id = ?
          AND deleted_at IS NULL
        ORDER BY position ASC, rowid ASC
        """,
        (app_id, page_id),
    ).fetchall()
    parts: list[str] = []
    for row in rows:
        text = str(row["text"] or "").strip()
        if text:
            parts.append(text)
        if row["type"] == "page_link":
            try:
                properties = json.loads(row["properties_json"])
            except (TypeError, ValueError):
                properties = {}
            target_id = str(properties.get("page_id") or "")
            if target_id:
                target = connection.execute(
                    "SELECT title FROM pages WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
                    (target_id, app_id),
                ).fetchone()
                if target is not None:
                    parts.append(str(target["title"]))
    return " ".join(parts)


def _slug(connection: sqlite3.Connection, app_id: str) -> str:
    row = connection.execute(
        "SELECT slug FROM apps WHERE id = ? AND disabled_at IS NULL", (app_id,)
    ).fetchone()
    return str(row["slug"]) if row is not None else ""


def _document(
    connection: sqlite3.Connection,
    app_id: str,
    page_row: sqlite3.Row,
    slug: str,
) -> dict[str, Any]:
    return {
        "source_type": SOURCE_TYPE,
        "source_id": page_row["id"],
        "title": page_row["title"],
        "body": _body(connection, app_id, page_row["id"]),
        "url": f"/a/{slug}/pages/{page_row['id']}" if slug else "",
    }


def index_page(connection: sqlite3.Connection, app_id: str, page_id: str) -> None:
    row = connection.execute(
        """
        SELECT * FROM pages WHERE id = ? AND app_id = ? AND deleted_at IS NULL
        """,
        (page_id, app_id),
    ).fetchone()
    if row is None:
        remove_document(connection, app_id, SOURCE_TYPE, page_id)
        return
    slug = _slug(connection, app_id)
    if not slug:
        remove_document(connection, app_id, SOURCE_TYPE, page_id)
        return
    document = _document(connection, app_id, row, slug)
    index_document(
        connection,
        app_id,
        document["source_type"],
        document["source_id"],
        document["title"],
        document["body"],
        document["url"],
    )


def remove_page_document(connection: sqlite3.Connection, app_id: str, page_id: str) -> None:
    remove_document(connection, app_id, SOURCE_TYPE, page_id)


def reindex_pages(connection: sqlite3.Connection, app_id: str) -> None:
    rows = connection.execute(
        "SELECT id FROM pages WHERE app_id = ? AND deleted_at IS NULL",
        (app_id,),
    ).fetchall()
    active = {str(row["id"]) for row in rows}
    indexed = connection.execute(
        """
        SELECT source_id FROM search_documents
        WHERE app_id = ? AND source_type = ?
        """,
        (app_id, SOURCE_TYPE),
    ).fetchall()
    for row in indexed:
        if str(row["source_id"]) not in active:
            remove_document(connection, app_id, SOURCE_TYPE, str(row["source_id"]))
    for page_id in active:
        index_page(connection, app_id, page_id)


def collect_documents(connection: sqlite3.Connection, app_id: str) -> list[dict[str, Any]]:
    slug = _slug(connection, app_id)
    if not slug:
        return []
    rows = connection.execute(
        """
        SELECT * FROM pages WHERE app_id = ? AND deleted_at IS NULL
        ORDER BY position ASC, created_at ASC, rowid ASC
        """,
        (app_id,),
    ).fetchall()
    return [_document(connection, app_id, row, slug) for row in rows]
