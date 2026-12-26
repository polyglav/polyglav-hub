from __future__ import annotations

import sqlite3
from typing import Any

from . import services


def _membership_role(connection: sqlite3.Connection, app_id: str, user_id: str) -> str:
    row = connection.execute(
        "SELECT role FROM memberships WHERE app_id = ? AND user_id = ?",
        (app_id, user_id),
    ).fetchone()
    return str(row["role"]) if row else ""


def _slug(connection: sqlite3.Connection, app_id: str) -> str:
    row = connection.execute("SELECT slug FROM apps WHERE id = ?", (app_id,)).fetchone()
    return str(row["slug"]) if row else ""


def _record(connection: sqlite3.Connection, app_id: str, target_id: str, entity: str) -> dict[str, Any] | None:
    if entity == "project":
        row = connection.execute(
            "SELECT id, title, id AS project_id FROM project_projects WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
            (target_id, app_id),
        ).fetchone()
    elif entity == "task":
        row = connection.execute(
            "SELECT id, title, project_id FROM project_tasks WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
            (target_id, app_id),
        ).fetchone()
    elif entity == "milestone":
        row = connection.execute(
            "SELECT id, title, project_id FROM project_milestones WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
            (target_id, app_id),
        ).fetchone()
    else:
        row = connection.execute(
            """
            SELECT p.id, p.title,
                   (SELECT pp.project_id FROM project_protocol_projects pp
                    WHERE pp.protocol_id = p.id AND pp.app_id = p.app_id
                    ORDER BY pp.created_at, pp.id LIMIT 1) AS project_id
            FROM project_protocols p
            WHERE p.id = ? AND p.app_id = ? AND p.deleted_at IS NULL
            """,
            (target_id, app_id),
        ).fetchone()
    return dict(row) if row else None


def _target(entity: str) -> dict[str, Any]:
    def lookup(connection, app_id, target_id):
        return _record(connection, app_id, target_id, entity)

    def exists(connection, app_id, target_id):
        return lookup(connection, app_id, target_id) is not None

    def can_access(connection, app_id, target_id, user_id):
        row = lookup(connection, app_id, target_id)
        if row is None:
            return False
        return services.can_access_project(
            connection, app_id, str(row["project_id"]), user_id,
            _membership_role(connection, app_id, user_id),
        )

    def title(connection, app_id, target_id):
        row = lookup(connection, app_id, target_id)
        return str(row["title"]) if row else ""

    def url(connection, app_id, target_id):
        row = lookup(connection, app_id, target_id)
        slug = _slug(connection, app_id)
        if row is None or not slug:
            return ""
        if entity == "project":
            return f"/a/{slug}/projects/{target_id}"
        if entity in {"task", "milestone"}:
            return f"/a/{slug}/projects/{row['project_id']}"
        return f"/a/{slug}/projects/{row['project_id']}/protocols/{target_id}"

    return {
        "key": f"projects.{entity}",
        "exists": exists,
        "can_access": can_access,
        "validate_anchor": lambda connection, app_id, target_id, anchor: anchor if isinstance(anchor, dict) else {},
        "title": title,
        "url": url,
    }


TARGETS = [_target(entity) for entity in ("project", "task", "milestone", "protocol")]
