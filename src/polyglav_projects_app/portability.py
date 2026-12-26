from __future__ import annotations

import sqlite3
from typing import Any

from polyglav_hub.domain.clock import new_id, now_iso


def export(connection: sqlite3.Connection, app_id: str) -> dict[str, Any]:
    def rows(table: str) -> list[dict[str, Any]]:
        return [
            dict(row)
            for row in connection.execute(
                f"SELECT * FROM {table} WHERE app_id = ? AND deleted_at IS NULL",
                (app_id,),
            )
        ]

    return {
        "projects": rows("project_projects"),
        "milestones": rows("project_milestones"),
        "tasks": rows("project_tasks"),
    }


def import_data(
    connection: sqlite3.Connection,
    app_id: str,
    data: dict[str, Any],
    file_ids: dict[str, str] | None = None,
) -> dict[str, dict[str, str]]:
    del file_ids
    owner = connection.execute(
        "SELECT user_id FROM memberships WHERE app_id = ? ORDER BY created_at LIMIT 1",
        (app_id,),
    ).fetchone()
    actor = str(owner["user_id"]) if owner else ""
    now = now_iso()
    mapping: dict[str, dict[str, str]] = {"projects": {}, "tasks": {}, "milestones": {}}
    for item in data.get("projects") or []:
        new_pk = new_id()
        mapping["projects"][str(item["id"])] = new_pk
        connection.execute(
            """
            INSERT INTO project_projects
                (id, app_id, title, description, status, planned_on, started_on, ended_on,
                 created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_pk, app_id, item["title"], item.get("description") or "",
                item.get("status") or "open", item.get("planned_on"), item.get("started_on"),
                item.get("ended_on"), actor, item.get("created_at") or now, now,
            ),
        )
    for item in data.get("milestones") or []:
        project_id = mapping["projects"].get(str(item["project_id"]))
        if not project_id:
            continue
        new_pk = new_id()
        mapping["milestones"][str(item["id"])] = new_pk
        connection.execute(
            """
            INSERT INTO project_milestones
                (id, app_id, project_id, title, due_on, status, kind, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_pk, app_id, project_id, item["title"], item.get("due_on"),
                item.get("status") or "open", item.get("kind") or "undefined",
                actor, item.get("created_at") or now, now,
            ),
        )
    for item in data.get("tasks") or []:
        project_id = mapping["projects"].get(str(item["project_id"]))
        if not project_id:
            continue
        milestone_id = mapping["milestones"].get(str(item.get("milestone_id") or ""))
        new_pk = new_id()
        mapping["tasks"][str(item["id"])] = new_pk
        connection.execute(
            """
            INSERT INTO project_tasks
                (id, app_id, project_id, milestone_id, parent_id, title, status, priority,
                 created_on, due_on, closed_on, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_pk, app_id, project_id, milestone_id, item["title"],
                item.get("status") or "open", item.get("priority") or "normal",
                item.get("created_on") or now[:10], item.get("due_on"), item.get("closed_on"),
                actor, item.get("created_at") or now, now,
            ),
        )
    for item in data.get("tasks") or []:
        parent_id = mapping["tasks"].get(str(item.get("parent_id") or ""))
        task_id = mapping["tasks"].get(str(item["id"]))
        if parent_id and task_id:
            connection.execute(
                "UPDATE project_tasks SET parent_id = ? WHERE id = ? AND app_id = ?",
                (parent_id, task_id, app_id),
            )
    return mapping


HANDLER = {"key": "projects.data", "export": export, "import_": import_data}
