from __future__ import annotations

import sqlite3
from typing import Any

from polyglav_hub.domain.clock import now_iso
from polyglav_hub.domain.trash import add_trash_entry

from . import services


def delete_project(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    actor_id: str,
) -> dict[str, Any]:
    project = services._project(connection, app_id, project_id)
    now = now_iso()
    connection.execute(
        "UPDATE project_projects SET deleted_at = ?, deleted_by = ?, updated_at = ? WHERE id = ?",
        (now, actor_id, now, project_id),
    )
    for table in ("project_tasks", "project_milestones"):
        connection.execute(
            f"UPDATE {table} SET deleted_at = ?, deleted_by = ?, updated_at = ? WHERE project_id = ? AND app_id = ?",
            (now, actor_id, now, project_id, app_id),
        )
    return add_trash_entry(
        connection,
        app_id,
        "projects.project",
        project_id,
        str(project["title"]),
        actor_id,
        payload={"deleted_at": now},
    )


def restore_project_trash(connection: sqlite3.Connection, entry: dict[str, Any]) -> None:
    app_id = str(entry["app_id"])
    project_id = str(entry["entity_id"])
    deleted_at = str((entry.get("payload") or {}).get("deleted_at") or entry.get("deleted_at") or "")
    connection.execute(
        "UPDATE project_projects SET deleted_at = NULL, deleted_by = NULL, updated_at = ? WHERE app_id = ? AND id = ?",
        (now_iso(), app_id, project_id),
    )
    for table in ("project_tasks", "project_milestones"):
        connection.execute(
            f"UPDATE {table} SET deleted_at = NULL, deleted_by = NULL, updated_at = ? WHERE app_id = ? AND project_id = ? AND deleted_at = ?",
            (now_iso(), app_id, project_id, deleted_at),
        )


def purge_project_trash(connection: sqlite3.Connection, entry: dict[str, Any]) -> None:
    app_id = str(entry["app_id"])
    project_id = str(entry["entity_id"])
    for table in (
        "project_task_blocks",
        "project_task_links",
        "project_task_people",
        "project_task_protocols",
        "project_access_grants",
        "project_tasks",
        "project_milestones",
        "project_protocol_projects",
        "project_projects",
    ):
        column = "project_id" if table not in {"project_tasks", "project_protocol_projects"} else "project_id"
        if table == "project_task_blocks":
            connection.execute(
                "DELETE FROM project_task_blocks WHERE app_id = ? AND task_id IN (SELECT id FROM project_tasks WHERE project_id = ?)",
                (app_id, project_id),
            )
        else:
            connection.execute(
                f"DELETE FROM {table} WHERE app_id = ? AND {column} = ?",
                (app_id, project_id),
            )


HANDLER = {
    "key": "projects.project",
    "restore": restore_project_trash,
    "purge": purge_project_trash,
}
