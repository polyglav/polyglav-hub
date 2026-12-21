from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path
from typing import Any


def collect_documents(connection: sqlite3.Connection, app_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT chat_sessions.id, chat_sessions.title, chat_sessions.updated_at,
               GROUP_CONCAT(chat_turns.content, ' ') AS body
        FROM chat_sessions
        LEFT JOIN chat_turns ON chat_turns.session_id = chat_sessions.id
             AND chat_turns.app_id = chat_sessions.app_id
        WHERE chat_sessions.app_id = ? AND chat_sessions.deleted_at IS NULL
        GROUP BY chat_sessions.id
        """,
        (app_id,),
    ).fetchall()
    slug_row = connection.execute("SELECT slug FROM apps WHERE id = ?", (app_id,)).fetchone()
    slug = str(slug_row["slug"]) if slug_row is not None else ""
    return [
        {
            "source_type": "chat.session",
            "source_id": row["id"],
            "title": row["title"],
            "body": str(row["body"] or "")[:20000],
            "url": f"/a/{slug}/chat/{row['id']}",
        }
        for row in rows
    ]


def export_handler() -> dict[str, Any]:
    def export(connection: sqlite3.Connection, app_id: str) -> dict[str, Any]:
        rows = connection.execute(
            "SELECT provider, base_url, model, mode, system_prompt, temperature, max_tokens, reasoning, web_search "
            "FROM chat_agent_profiles WHERE app_id = ? AND app_key = 'chat'",
            (app_id,),
        ).fetchall()
        profiles = []
        for row in rows:
            item = dict(row)
            item["web_search"] = bool(item.get("web_search"))
            profiles.append(item)
        return {"profiles": profiles}

    def import_(connection: sqlite3.Connection, app_id: str, data: dict[str, Any], file_ids: dict[str, str]) -> dict[str, Any]:
        return {}

    return {"key": "chat.data", "export": export, "import_": import_}


def uninstall_handler() -> dict[str, Any]:
    def cleanup(connection: sqlite3.Connection, app_id: str) -> None:
        connection.execute("DELETE FROM chat_turns WHERE app_id = ?", (app_id,))
        connection.execute("DELETE FROM chat_sessions WHERE app_id = ?", (app_id,))
        connection.execute("DELETE FROM chat_agent_profiles WHERE app_id = ?", (app_id,))
        from flask import current_app, has_app_context

        if has_app_context():
            data_dir = Path(str(current_app.config.get("DATA_DIR") or "data"))
            for path in (
                data_dir / "agents" / app_id,
                data_dir / "secrets" / "apps" / app_id,
            ):
                if path.exists():
                    shutil.rmtree(path, ignore_errors=True)

    return {"key": "chat.cleanup", "cleanup": cleanup}


def trash_handler() -> dict[str, Any]:
    from .services import purge_session, restore_session

    def restore(connection: sqlite3.Connection, entry: dict[str, Any]) -> None:
        restore_session(connection, str(entry["app_id"]), str(entry["entity_id"]))

    def purge(connection: sqlite3.Connection, entry: dict[str, Any]) -> None:
        purge_session(connection, str(entry["app_id"]), str(entry["entity_id"]))

    return {"key": "chat.session", "restore": restore, "purge": purge}
