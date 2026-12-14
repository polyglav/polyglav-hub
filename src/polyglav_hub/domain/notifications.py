from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from flask import current_app, has_app_context

from ..errors import ApiError
from .clock import new_id, now_iso


def notification_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "user_id": row["user_id"],
        "type": row["type"],
        "title": row["title"],
        "body": row["body"],
        "url": row["url"],
        "actor_id": row["actor_id"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "read_at": row["read_at"],
        "created_at": row["created_at"],
    }


def _dispatch(record: dict[str, Any]) -> None:
    if not has_app_context():
        return
    registry = current_app.extensions.get("extensions")
    if registry is None:
        return
    for item in registry.active_contributions("notification_channels"):
        channel = item["value"]
        try:
            if callable(channel):
                channel(dict(record))
            elif isinstance(channel, dict) and callable(channel.get("send")):
                channel["send"](dict(record))
        except Exception:  # noqa: BLE001 - delivery channels are isolated
            continue


def create_notification(
    connection: sqlite3.Connection,
    user_id: str,
    notification_type: str,
    title: str,
    *,
    body: str = "",
    url: str = "",
    app_id: str | None = None,
    actor_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    dedupe_window: int = 300,
) -> dict[str, Any] | None:
    if actor_id is not None and actor_id == user_id:
        return None
    if not notification_type or not title:
        raise ApiError("validation_error", "Notification type and title are required", 422)
    if dedupe_window and actor_id:
        cutoff = (
            datetime.now(timezone.utc) - timedelta(seconds=int(dedupe_window))
        ).isoformat(timespec="seconds")
        existing = connection.execute(
            """
            SELECT id FROM notifications
            WHERE user_id = ? AND type = ? AND actor_id = ?
              AND COALESCE(app_id, '') = ? AND COALESCE(entity_type, '') = ?
              AND COALESCE(entity_id, '') = ?
              AND created_at >= ?
            LIMIT 1
            """,
            (
                user_id,
                notification_type,
                actor_id,
                app_id or "",
                entity_type or "",
                entity_id or "",
                cutoff,
            ),
        ).fetchone()
        if existing is not None:
            return None
    notification_id = new_id()
    connection.execute(
        """
        INSERT INTO notifications
            (id, app_id, user_id, type, title, body, url, actor_id,
             entity_type, entity_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            notification_id,
            app_id,
            user_id,
            notification_type,
            title,
            body,
            url,
            actor_id,
            entity_type,
            entity_id,
            now_iso(),
        ),
    )
    row = connection.execute(
        "SELECT * FROM notifications WHERE id = ?", (notification_id,)
    ).fetchone()
    record = notification_dict(row) or {}
    _dispatch(record)
    return record


def list_notifications(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    app_id: str | None = None,
    unread_only: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    query = "SELECT * FROM notifications WHERE user_id = ?"
    params: list[Any] = [user_id]
    if app_id:
        query += " AND app_id = ?"
        params.append(app_id)
    if unread_only:
        query += " AND read_at IS NULL"
    query += " ORDER BY created_at DESC, rowid DESC LIMIT ? OFFSET ?"
    params.extend([max(1, min(int(limit), 200)), max(0, int(offset))])
    return [notification_dict(row) or {} for row in connection.execute(query, params).fetchall()]


def count_notifications(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    app_id: str | None = None,
    unread_only: bool = False,
) -> int:
    query = "SELECT COUNT(*) FROM notifications WHERE user_id = ?"
    params: list[Any] = [user_id]
    if app_id:
        query += " AND app_id = ?"
        params.append(app_id)
    if unread_only:
        query += " AND read_at IS NULL"
    return int(connection.execute(query, params).fetchone()[0])


def unread_count(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    app_id: str | None = None,
) -> int:
    query = "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND read_at IS NULL"
    params: list[Any] = [user_id]
    if app_id:
        query += " AND app_id = ?"
        params.append(app_id)
    return int(connection.execute(query, params).fetchone()[0])


def mark_read(
    connection: sqlite3.Connection,
    notification_id: str,
    user_id: str,
) -> dict[str, Any]:
    row = connection.execute(
        "SELECT * FROM notifications WHERE id = ? AND user_id = ?",
        (notification_id, user_id),
    ).fetchone()
    if row is None:
        raise ApiError("not_found", "Notification not found", 404)
    if row["read_at"] is None:
        connection.execute(
            "UPDATE notifications SET read_at = ? WHERE id = ?",
            (now_iso(), notification_id),
        )
    updated = connection.execute(
        "SELECT * FROM notifications WHERE id = ?", (notification_id,)
    ).fetchone()
    return notification_dict(updated) or {}


def mark_all_read(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    app_id: str | None = None,
) -> int:
    query = "UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL"
    params: list[Any] = [now_iso(), user_id]
    if app_id:
        query += " AND app_id = ?"
        params.append(app_id)
    return int(connection.execute(query, params).rowcount)
