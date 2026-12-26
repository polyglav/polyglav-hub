from __future__ import annotations

import sqlite3
from typing import Any


def _slug(connection: sqlite3.Connection, app_id: str) -> str:
    row = connection.execute(
        "SELECT slug FROM apps WHERE id = ? AND disabled_at IS NULL", (app_id,)
    ).fetchone()
    return str(row["slug"]) if row else ""


def collect(connection: sqlite3.Connection, app_id: str) -> list[dict[str, Any]]:
    slug = _slug(connection, app_id)
    if not slug:
        return []
    documents: list[dict[str, Any]] = []
    for row in connection.execute(
        "SELECT id, title, description FROM project_projects WHERE app_id = ? AND deleted_at IS NULL",
        (app_id,),
    ):
        documents.append(
            {
                "source_type": "projects.project",
                "source_id": row["id"],
                "title": row["title"],
                "body": row["description"] or "",
                "url": f"/a/{slug}/projects/{row['id']}",
            }
        )
    for table, source in (
        ("project_tasks", "projects.task"),
        ("project_milestones", "projects.milestone"),
    ):
        for row in connection.execute(
            f"SELECT id, project_id, title FROM {table} WHERE app_id = ? AND deleted_at IS NULL",
            (app_id,),
        ):
            documents.append(
                {
                    "source_type": source,
                    "source_id": row["id"],
                    "title": row["title"],
                    "body": "",
                    "url": f"/a/{slug}/projects/{row['project_id']}",
                }
            )
    for row in connection.execute(
        """
        SELECT p.id, p.title,
               (SELECT pp.project_id FROM project_protocol_projects pp
                WHERE pp.protocol_id = p.id AND pp.app_id = p.app_id
                ORDER BY pp.created_at, pp.id LIMIT 1) AS project_id
        FROM project_protocols p WHERE p.app_id = ? AND p.deleted_at IS NULL
        """,
        (app_id,),
    ):
        if not row["project_id"]:
            continue
        documents.append(
            {
                "source_type": "projects.protocol",
                "source_id": row["id"],
                "title": row["title"],
                "body": "",
                "url": f"/a/{slug}/projects/{row['project_id']}/protocols/{row['id']}",
            }
        )
    return documents
