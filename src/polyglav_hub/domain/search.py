from __future__ import annotations

import json
import re
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Protocol

from flask import current_app, has_app_context

from .apps import get_app
from .clock import new_id, now_iso

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_SNIPPET_RE = re.compile(r"\s+")


class SearchBackend(Protocol):
    def index(
        self,
        connection: sqlite3.Connection,
        *,
        app_id: str,
        source_type: str,
        source_id: str,
        title: str,
        body: str,
        url: str,
    ) -> None: ...

    def remove(
        self,
        connection: sqlite3.Connection,
        *,
        app_id: str,
        source_type: str,
        source_id: str,
    ) -> None: ...

    def delete_app(self, connection: sqlite3.Connection, app_id: str) -> None: ...

    def query(
        self,
        connection: sqlite3.Connection,
        query: str,
        *,
        app_ids: set[str] | None,
        limit: int,
        offset: int,
    ) -> list[dict[str, Any]]: ...


class FTS5SearchBackend:
    def remove(
        self,
        connection: sqlite3.Connection,
        *,
        app_id: str,
        source_type: str,
        source_id: str,
    ) -> None:
        connection.execute(
            "DELETE FROM search_documents WHERE app_id = ? AND source_type = ? AND source_id = ?",
            (app_id, source_type, source_id),
        )
        connection.execute(
            "DELETE FROM search_fts WHERE app_id = ? AND source_type = ? AND source_id = ?",
            (app_id, source_type, source_id),
        )

    def index(
        self,
        connection: sqlite3.Connection,
        *,
        app_id: str,
        source_type: str,
        source_id: str,
        title: str,
        body: str,
        url: str,
    ) -> None:
        self.remove(
            connection,
            app_id=app_id,
            source_type=source_type,
            source_id=source_id,
        )
        connection.execute(
            """
            INSERT INTO search_documents
                (id, app_id, source_type, source_id, title, body, url, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (new_id(), app_id, source_type, source_id, title, body, url, now_iso()),
        )
        connection.execute(
            """
            INSERT INTO search_fts (source_type, source_id, app_id, title, body, url)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (source_type, source_id, app_id, title, body, url),
        )

    def delete_app(self, connection: sqlite3.Connection, app_id: str) -> None:
        connection.execute("DELETE FROM search_documents WHERE app_id = ?", (app_id,))
        connection.execute("DELETE FROM search_fts WHERE app_id = ?", (app_id,))

    def query(
        self,
        connection: sqlite3.Connection,
        query: str,
        *,
        app_ids: set[str] | None,
        limit: int,
        offset: int,
    ) -> list[dict[str, Any]]:
        if app_ids is not None and not app_ids:
            return []
        params: list[Any] = [query]
        scope_sql = ""
        if app_ids is not None:
            placeholders = ",".join("?" for _ in app_ids)
            scope_sql = f" AND app_id IN ({placeholders})"
            params.extend(sorted(app_ids))
        params.extend([max(1, min(limit, 100)), max(0, offset)])
        sql = (
            "SELECT source_type, source_id, app_id, title, body, url, "
            "bm25(search_fts) AS rank FROM search_fts WHERE search_fts MATCH ?"
            + scope_sql
            + " ORDER BY rank, source_id LIMIT ? OFFSET ?"
        )
        try:
            rows = connection.execute(sql, params).fetchall()
        except sqlite3.OperationalError:
            return []
        return [
            {
                "source_type": row["source_type"],
                "source_id": row["source_id"],
                "app_id": row["app_id"],
                "title": row["title"],
                "body": row["body"],
                "url": row["url"],
            }
            for row in rows
        ]


_backend: SearchBackend = FTS5SearchBackend()


def set_search_backend(backend: SearchBackend) -> None:
    global _backend
    _backend = backend


def clean_query(query: str) -> str:
    return " ".join(_TOKEN_RE.findall(str(query or "")))


def _snippet(body: str, tokens: list[str], length: int = 180) -> str:
    text = _SNIPPET_RE.sub(" ", str(body or "")).strip()
    if len(text) <= length:
        return text
    lower = text.lower()
    position = 0
    for token in tokens:
        found = lower.find(token.lower())
        if found >= 0:
            position = max(0, found - 40)
            break
    return text[position : position + length]


def accessible_app_ids(connection: sqlite3.Connection, user_id: str) -> set[str]:
    rows = connection.execute(
        """
        SELECT apps.id FROM apps
        JOIN memberships ON memberships.app_id = apps.id
        WHERE memberships.user_id = ?
          AND apps.disabled_at IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM app_visibility
              WHERE app_visibility.app_id = apps.id
                AND app_visibility.user_id = ?
                AND app_visibility.visible = 0
          )
        """,
        (user_id, user_id),
    ).fetchall()
    return {str(row["id"]) for row in rows}


def index_document(
    connection: sqlite3.Connection,
    app_id: str,
    source_type: str,
    source_id: str,
    title: str,
    body: str = "",
    url: str = "",
) -> None:
    _backend.index(
        connection,
        app_id=app_id,
        source_type=source_type,
        source_id=source_id,
        title=title,
        body=body,
        url=url,
    )


def remove_document(
    connection: sqlite3.Connection,
    app_id: str,
    source_type: str,
    source_id: str,
) -> None:
    _backend.remove(
        connection,
        app_id=app_id,
        source_type=source_type,
        source_id=source_id,
    )


def refresh_app_search_document(connection: sqlite3.Connection, app_id: str) -> None:
    row = connection.execute(
        "SELECT * FROM apps WHERE id = ?", (app_id,)
    ).fetchone()
    if row is None:
        _backend.delete_app(connection, app_id)
        return
    if row["disabled_at"] is not None:
        _backend.remove(
            connection,
            app_id=app_id,
            source_type="app",
            source_id=app_id,
        )
        return
    _backend.index(
        connection,
        app_id=app_id,
        source_type="app",
        source_id=app_id,
        title=str(row["name"]),
        body=str(row["description"] or ""),
        url=f"/a/{row['slug']}",
    )


def _extension_indexers() -> list[Any]:
    if not has_app_context():
        return []
    registry = current_app.extensions.get("extensions")
    if registry is None:
        return []
    values = []
    for item in registry.active_contributions("search_indexers"):
        value = item["value"]
        if callable(value):
            values.append(value)
        elif isinstance(value, dict) and callable(value.get("collect")):
            values.append(value["collect"])
    return values


def reindex_app(connection: sqlite3.Connection, app_id: str) -> int:
    row = connection.execute(
        "SELECT * FROM apps WHERE id = ? AND disabled_at IS NULL", (app_id,)
    ).fetchone()
    if row is None:
        _backend.delete_app(connection, app_id)
        return 0
    _backend.delete_app(connection, app_id)
    count = 0
    index_document(
        connection,
        app_id,
        "app",
        app_id,
        str(row["name"]),
        str(row["description"] or ""),
        f"/a/{row['slug']}",
    )
    count += 1
    for collector in _extension_indexers():
        try:
            documents = collector(connection, app_id)
        except Exception:  # noqa: BLE001 - isolate indexers
            continue
        for document in documents or []:
            if not isinstance(document, dict) or not document.get("source_id"):
                continue
            index_document(
                connection,
                app_id,
                str(document.get("source_type") or "extension"),
                str(document["source_id"]),
                str(document.get("title") or ""),
                str(document.get("body") or ""),
                str(document.get("url") or ""),
            )
            count += 1
    return count


def search_documents(
    connection: sqlite3.Connection,
    query: str,
    *,
    user_id: str,
    app_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    clean = clean_query(query)
    if not clean:
        return []
    allowed = accessible_app_ids(connection, user_id)
    if app_id:
        if app_id not in allowed:
            return []
        allowed = {app_id}
    rows = _backend.query(
        connection,
        clean,
        app_ids=allowed,
        limit=limit,
        offset=offset,
    )
    tokens = clean.split()
    return [
        {
            "source_type": row["source_type"],
            "source_id": row["source_id"],
            "app_id": row["app_id"],
            "title": row["title"],
            "snippet": _snippet(row["body"], tokens),
            "url": row["url"],
        }
        for row in rows
    ]


def web_search(
    query: str,
    *,
    endpoint: str = "",
    token: str = "",
    limit: int = 5,
) -> list[dict[str, Any]]:
    if not endpoint or not clean_query(query):
        return []
    params = urllib.parse.urlencode({"q": query, "limit": limit})
    url = endpoint + ("&" if "?" in endpoint else "?") + params
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=5.0) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return []
    raw_results = payload.get("results", payload) if isinstance(payload, dict) else payload
    if not isinstance(raw_results, list):
        return []
    results = []
    for item in raw_results[:limit]:
        if not isinstance(item, dict):
            continue
        results.append(
            {
                "title": str(item.get("title") or ""),
                "snippet": str(item.get("snippet") or item.get("body") or ""),
                "url": str(item.get("url") or ""),
            }
        )
    return results


def delete_app_documents(connection: sqlite3.Connection, app_id: str) -> None:
    _backend.delete_app(connection, app_id)
