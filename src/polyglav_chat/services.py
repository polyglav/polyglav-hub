from __future__ import annotations

import json
import sqlite3
from typing import Any

from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.errors import ApiError

SCOPES = ("app", "global", "web")
REQUESTED_TITLE = "New chat"


def session_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "user_id": row["user_id"],
        "title": row["title"],
        "scope": row["scope"],
        "context_app_id": row["context_app_id"],
        "deleted_at": row["deleted_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def turn_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    try:
        tools = json.loads(row["tools_json"] or "[]")
    except (TypeError, ValueError):
        tools = []
    try:
        usage = json.loads(row["usage_json"] or "{}")
    except (TypeError, ValueError):
        usage = {}
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "user_id": row["user_id"],
        "prompt": row["prompt"],
        "content": row["content"],
        "thinking": row["thinking"],
        "tools": tools,
        "status": row["status"],
        "error": row["error"],
        "usage": usage,
        "cost": float(row["cost"] or 0),
        "model": row["model"],
        "provider": row["provider"],
        "mode": row["mode"],
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
    }


def list_sessions(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    *,
    query: str = "",
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    needle = str(query or "").strip().lower()
    sql = (
        "SELECT * FROM chat_sessions WHERE app_id = ? AND user_id = ?"
        + ("" if include_deleted else " AND deleted_at IS NULL")
    )
    params: list[Any] = [app_id, user_id]
    if needle:
        sql += " AND lower(title) LIKE ?"
        params.append(f"%{needle}%")
    sql += " ORDER BY updated_at DESC, created_at DESC"
    return [session_dict(row) or {} for row in connection.execute(sql, params).fetchall()]


def require_session(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
    *,
    include_deleted: bool = False,
) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM chat_sessions WHERE id = ? AND app_id = ? AND user_id = ?",
        (session_id, app_id, user_id),
    ).fetchone()
    if row is None or (not include_deleted and row["deleted_at"] is not None):
        raise ApiError("not_found", "Session not found", 404)
    return row


def create_session(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    *,
    title: Any = None,
    scope: str = "app",
    context_app_id: str | None = None,
) -> dict[str, Any]:
    if scope not in SCOPES:
        raise ApiError("validation_error", "Unknown chat scope", 422, {"field": "scope"})
    clean_title = str(title or "").strip()[:200] or REQUESTED_TITLE
    session_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO chat_sessions
            (id, app_id, app_key, user_id, title, scope, context_app_id, created_at, updated_at)
        VALUES (?, ?, 'chat', ?, ?, ?, ?, ?, ?)
        """,
        (session_id, app_id, user_id, clean_title, scope, context_app_id, now, now),
    )
    return session_dict(require_session(connection, app_id, user_id, session_id)) or {}


def rename_session(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
    title: Any,
) -> dict[str, Any]:
    require_session(connection, app_id, user_id, session_id)
    clean = str(title or "").strip()[:200]
    if not clean:
        raise ApiError("validation_error", "Session title is required", 422, {"field": "title"})
    connection.execute(
        "UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ? AND app_id = ?",
        (clean, now_iso(), session_id, app_id),
    )
    return session_dict(require_session(connection, app_id, user_id, session_id)) or {}


def delete_session(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
) -> dict[str, Any]:
    row = require_session(connection, app_id, user_id, session_id)
    now = now_iso()
    connection.execute(
        "UPDATE chat_sessions SET deleted_at = ?, deleted_by = ?, updated_at = ? WHERE id = ?",
        (now, user_id, now, session_id),
    )
    from polyglav_hub.domain.trash import add_trash_entry
    from flask import has_app_context

    if has_app_context():
        try:
            add_trash_entry(
                connection,
                app_id,
                "chat.session",
                session_id,
                str(row["title"]),
                user_id,
                payload={"deleted_at": now},
            )
        except ApiError:
            pass
    return session_dict(
        require_session(connection, app_id, user_id, session_id, include_deleted=True)
    ) or {}


def restore_session(
    connection: sqlite3.Connection,
    app_id: str,
    session_id: str,
) -> None:
    connection.execute(
        "UPDATE chat_sessions SET deleted_at = NULL, deleted_by = NULL, updated_at = ? WHERE id = ? AND app_id = ?",
        (now_iso(), session_id, app_id),
    )


def purge_session(
    connection: sqlite3.Connection,
    app_id: str,
    session_id: str,
) -> None:
    connection.execute("DELETE FROM chat_turns WHERE app_id = ? AND session_id = ?", (app_id, session_id))
    connection.execute("DELETE FROM chat_sessions WHERE app_id = ? AND id = ?", (app_id, session_id))


def list_turns(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
) -> list[dict[str, Any]]:
    require_session(connection, app_id, user_id, session_id)
    rows = connection.execute(
        "SELECT * FROM chat_turns WHERE app_id = ? AND session_id = ? ORDER BY created_at ASC, rowid ASC",
        (app_id, session_id),
    ).fetchall()
    return [turn_dict(row) or {} for row in rows]


def create_turn(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
    prompt: str,
    *,
    provider: str = "",
    model: str = "",
    mode: str = "read",
) -> dict[str, Any]:
    session = require_session(connection, app_id, user_id, session_id)
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        raise ApiError("validation_error", "Prompt is required", 422, {"field": "prompt"})
    turn_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO chat_turns
            (id, app_id, app_key, session_id, user_id, prompt, status,
             model, provider, mode, created_at)
        VALUES (?, ?, 'chat', ?, ?, ?, 'running', ?, ?, ?, ?)
        """,
        (turn_id, app_id, session_id, user_id, clean_prompt, model, provider, mode, now),
    )
    if str(session["title"]) == REQUESTED_TITLE:
        title = clean_prompt.replace("\n", " ").strip()[:80] or REQUESTED_TITLE
        connection.execute(
            "UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ?",
            (title, now, session_id),
        )
    row = connection.execute("SELECT * FROM chat_turns WHERE id = ?", (turn_id,)).fetchone()
    return turn_dict(row) or {}


def update_turn(
    connection: sqlite3.Connection,
    app_id: str,
    turn_id: str,
    *,
    content: str | None = None,
    thinking: str | None = None,
    tools: list[dict[str, Any]] | None = None,
    status: str | None = None,
    error: str | None = None,
    usage: dict[str, Any] | None = None,
    cost: float | None = None,
) -> dict[str, Any]:
    row = connection.execute(
        "SELECT * FROM chat_turns WHERE id = ? AND app_id = ?", (turn_id, app_id)
    ).fetchone()
    if row is None:
        raise ApiError("not_found", "Turn not found", 404)
    connection.execute(
        """
        UPDATE chat_turns SET
            content = ?, thinking = ?, tools_json = ?, status = ?, error = ?,
            usage_json = ?, cost = ?, finished_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (
            row["content"] if content is None else content,
            row["thinking"] if thinking is None else thinking,
            row["tools_json"] if tools is None else json.dumps(tools, sort_keys=True),
            row["status"] if status is None else status,
            row["error"] if error is None else error,
            row["usage_json"] if usage is None else json.dumps(usage, sort_keys=True),
            row["cost"] if cost is None else float(cost),
            row["finished_at"] if status in (None, "running") else now_iso(),
            turn_id,
            app_id,
        ),
    )
    updated = connection.execute("SELECT * FROM chat_turns WHERE id = ?", (turn_id,)).fetchone()
    return turn_dict(updated) or {}


def export_session(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
    fmt: str = "json",
) -> dict[str, Any] | str:
    session = session_dict(require_session(connection, app_id, user_id, session_id)) or {}
    turns = list_turns(connection, app_id, user_id, session_id)
    if fmt == "json":
        return {"session": session, "turns": turns}
    if fmt != "md":
        raise ApiError("validation_error", "Unsupported export format", 422, {"field": "format"})
    lines = [f"# {session.get('title', 'Chat')}", ""]
    for turn in turns:
        lines.append(f"## User")
        lines.append(turn["prompt"])
        lines.append("")
        lines.append(f"## Polyglav")
        lines.append(turn["content"] or "")
        lines.append("")
    return "\n".join(lines).strip() + "\n"
