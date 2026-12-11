from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from typing import Any

from .clock import new_id, now_iso


def audit_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    try:
        details = json.loads(row["details"])
    except (TypeError, ValueError):
        details = {}
    return {
        "id": row["id"],
        "actor_id": row["actor_id"],
        "app_id": row["app_id"],
        "action": row["action"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "details": details,
        "ip_address": row["ip_address"],
        "user_agent": row["user_agent"],
        "created_at": row["created_at"],
    }


def write_audit(
    connection: sqlite3.Connection,
    actor_id: str | None,
    action: str,
    entity_type: str,
    entity_id: str | None = None,
    *,
    app_id: str | None = None,
    details: Mapping[str, Any] | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    audit_id = new_id()
    payload = json.dumps(dict(details or {}), sort_keys=True)
    connection.execute(
        """
        INSERT INTO audit_log
            (id, actor_id, app_id, action, entity_type, entity_id, details,
             ip_address, user_agent, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            audit_id,
            actor_id,
            app_id,
            action,
            entity_type,
            entity_id,
            payload,
            ip_address,
            user_agent,
            created_at or now_iso(),
        ),
    )
    row = connection.execute("SELECT * FROM audit_log WHERE id = ?", (audit_id,)).fetchone()
    return audit_dict(row) or {}


def list_audit(
    connection: sqlite3.Connection,
    *,
    actor_id: str | None = None,
    app_id: str | None = None,
    action: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    for column, value in (
        ("actor_id", actor_id),
        ("app_id", app_id),
        ("action", action),
        ("entity_type", entity_type),
        ("entity_id", entity_id),
    ):
        if value is not None:
            clauses.append(f"{column} = ?")
            params.append(value)
    query = "SELECT * FROM audit_log"
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?"
    params.extend([max(1, min(limit, 200)), max(0, offset)])
    rows = connection.execute(query, params).fetchall()
    return [audit_dict(row) or {} for row in rows]
