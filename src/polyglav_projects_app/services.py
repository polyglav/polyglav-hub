from __future__ import annotations

import json
import sqlite3
from typing import Any

from polyglav_hub.domain.app_settings import get_app_settings
from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.errors import ApiError

PROJECT_ROLES = ("owner", "manager", "editor", "commenter", "viewer")
ROLE_RANK = {role: index for index, role in enumerate(PROJECT_ROLES)}
ADMIN_APP_ROLES = {"owner", "admin"}


def list_projects(
    connection: sqlite3.Connection, app_id: str, user_id: str, app_role: str = ""
) -> list[dict[str, Any]]:
    if app_role in ADMIN_APP_ROLES:
        rows = connection.execute(
            """
            SELECT * FROM project_projects
            WHERE app_id = ? AND deleted_at IS NULL
            ORDER BY updated_at DESC, id
            """,
            (app_id,),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT DISTINCT p.*
            FROM project_projects p
            JOIN project_access_grants g
              ON g.project_id = p.id AND g.app_id = p.app_id AND g.deleted_at IS NULL
            WHERE p.app_id = ? AND p.deleted_at IS NULL
              AND (
                (g.subject_type = 'user' AND g.subject_id = ?)
                OR (
                  g.subject_type = 'team' AND EXISTS (
                    SELECT 1 FROM project_team_members m
                    WHERE m.app_id = g.app_id AND m.team_id = g.subject_id
                      AND m.user_id = ? AND m.deleted_at IS NULL
                  )
                )
              )
            ORDER BY p.updated_at DESC, p.id
            """,
            (app_id, user_id, user_id),
        ).fetchall()
    return [dict(row) for row in rows]


def _project(connection: sqlite3.Connection, app_id: str, project_id: str) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM project_projects WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (project_id, app_id),
    ).fetchone()
    if row is None:
        raise ApiError("not_found", "Project not found", 404)
    return row


def create_project(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    title: str,
    *,
    description: str = "",
    planned_on: str | None = None,
) -> dict[str, Any]:
    title = title.strip()
    if not title:
        raise ApiError("validation_error", "Title is required", 422, {"field": "title"})
    project_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO project_projects
            (id, app_id, title, description, status, planned_on, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, 'open', ?, ?, ?, ?)
        """,
        (project_id, app_id, title, description.strip(), planned_on, user_id, now, now),
    )
    _upsert_grant(connection, app_id, project_id, "user", user_id, "owner", user_id)
    return dict(_project(connection, app_id, project_id))


def _upsert_grant(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    subject_type: str,
    subject_id: str,
    role: str,
    actor_id: str,
) -> None:
    if subject_type not in {"user", "team"}:
        raise ApiError("validation_error", "Invalid grant subject", 422)
    if role not in PROJECT_ROLES:
        raise ApiError("validation_error", "Invalid project role", 422)
    now = now_iso()
    existing = connection.execute(
        """
        SELECT id FROM project_access_grants
        WHERE app_id = ? AND project_id = ? AND subject_type = ? AND subject_id = ?
        """,
        (app_id, project_id, subject_type, subject_id),
    ).fetchone()
    if existing:
        connection.execute(
            """
            UPDATE project_access_grants
            SET role = ?, deleted_at = NULL, deleted_by = NULL, granted_by = ?, updated_at = ?
            WHERE id = ?
            """,
            (role, actor_id, now, existing["id"]),
        )
        return
    connection.execute(
        """
        INSERT INTO project_access_grants
            (id, app_id, project_id, subject_type, subject_id, role, granted_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (new_id(), app_id, project_id, subject_type, subject_id, role, actor_id, now, now),
    )


def update_project(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    actor_id: str,
    *,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    planned_on: str | None = None,
    app_role: str = "",
) -> dict[str, Any]:
    require_project_role(connection, app_id, project_id, actor_id, "editor", app_role)
    current = _project(connection, app_id, project_id)
    if status is not None and status not in {"open", "started", "finished", "canceled"}:
        raise ApiError("validation_error", "Invalid project status", 422, {"field": "status"})
    next_title = str(current["title"]) if title is None else title.strip()
    if not next_title:
        raise ApiError("validation_error", "Title is required", 422, {"field": "title"})
    now = now_iso()
    started_on = current["started_on"]
    ended_on = current["ended_on"]
    if status == "started" and not started_on:
        started_on = now[:10]
    elif status in {"finished", "canceled"} and not ended_on:
        ended_on = now[:10]
    connection.execute(
        """
        UPDATE project_projects
        SET title = ?, description = ?, status = ?, planned_on = ?,
            started_on = ?, ended_on = ?, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (
            next_title,
            str(current["description"]) if description is None else description.strip(),
            str(current["status"]) if status is None else status,
            current["planned_on"] if planned_on is None else planned_on,
            started_on,
            ended_on,
            now,
            project_id,
            app_id,
        ),
    )
    return dict(_project(connection, app_id, project_id))


def list_tasks(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    user_id: str,
    app_role: str = "",
) -> list[dict[str, Any]]:
    require_project_role(connection, app_id, project_id, user_id, "viewer", app_role)
    return [dict(row) for row in _task_rows(connection, app_id, project_id)]


def create_milestone(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    actor_id: str,
    title: str,
    *,
    due_on: str | None = None,
    app_role: str = "",
) -> dict[str, Any]:
    require_project_role(connection, app_id, project_id, actor_id, "editor", app_role)
    title = title.strip()
    if not title:
        raise ApiError("validation_error", "Title is required", 422, {"field": "title"})
    milestone_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO project_milestones
            (id, app_id, project_id, title, due_on, status, kind, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, 'open', 'undefined', ?, ?, ?)
        """,
        (milestone_id, app_id, project_id, title, due_on, actor_id, now, now),
    )
    return dict(
        connection.execute(
            "SELECT * FROM project_milestones WHERE id = ?", (milestone_id,)
        ).fetchone()
    )


def list_milestones(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    user_id: str,
    app_role: str = "",
) -> list[dict[str, Any]]:
    require_project_role(connection, app_id, project_id, user_id, "viewer", app_role)
    rows = connection.execute(
        """
        SELECT * FROM project_milestones
        WHERE app_id = ? AND project_id = ? AND deleted_at IS NULL
        ORDER BY due_on IS NULL, due_on, title
        """,
        (app_id, project_id),
    ).fetchall()
    return [dict(row) for row in rows]


def _notify(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    actor_id: str,
    kind: str,
    title: str,
    url: str,
    entity_type: str,
    entity_id: str,
) -> None:
    from polyglav_hub.domain.notifications import create_notification

    create_notification(
        connection,
        user_id,
        kind,
        title,
        app_id=app_id,
        actor_id=actor_id,
        url=url,
        entity_type=entity_type,
        entity_id=entity_id,
    )


def assign_task_person(
    connection: sqlite3.Connection,
    app_id: str,
    task_id: str,
    person_id: str,
    actor_id: str,
    app_role: str = "",
) -> dict[str, Any]:
    task = connection.execute(
        "SELECT * FROM project_tasks WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (task_id, app_id),
    ).fetchone()
    if task is None:
        raise ApiError("not_found", "Task not found", 404)
    require_project_role(connection, app_id, str(task["project_id"]), actor_id, "editor", app_role)
    person = connection.execute(
        "SELECT * FROM project_people WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (person_id, app_id),
    ).fetchone()
    if person is None:
        raise ApiError("validation_error", "Person not found", 422)
    if str(task["assignee_person_id"] or "") == person_id:
        return dict(task)
    connection.execute(
        "UPDATE project_tasks SET assignee_person_id = ?, updated_at = ? WHERE id = ?",
        (person_id, now_iso(), task_id),
    )
    if person["user_id"]:
        slug_row = connection.execute("SELECT slug FROM apps WHERE id = ?", (app_id,)).fetchone()
        slug = str(slug_row["slug"]) if slug_row else ""
        _notify(
            connection,
            app_id,
            str(person["user_id"]),
            actor_id,
            "projects.task_assigned",
            f"Assigned to {task['title']}",
            f"/a/{slug}/projects/{task['project_id']}",
            "projects.task",
            task_id,
        )
    return dict(
        connection.execute("SELECT * FROM project_tasks WHERE id = ?", (task_id,)).fetchone()
    )


def grant_access(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    actor_id: str,
    subject_type: str,
    subject_id: str,
    role: str,
) -> None:
    project = _project(connection, app_id, project_id)
    _upsert_grant(connection, app_id, project_id, subject_type, subject_id, role, actor_id)
    if subject_type == "user":
        slug_row = connection.execute("SELECT slug FROM apps WHERE id = ?", (app_id,)).fetchone()
        slug = str(slug_row["slug"]) if slug_row else ""
        _notify(
            connection,
            app_id,
            subject_id,
            actor_id,
            "projects.project_shared",
            f"Shared project {project['title']}",
            f"/a/{slug}/projects/{project_id}",
            "projects.project",
            project_id,
        )


def list_access_grants(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    actor_id: str,
    app_role: str = "",
) -> list[dict[str, Any]]:
    require_project_role(connection, app_id, project_id, actor_id, "manager", app_role)
    rows = connection.execute(
        """
        SELECT g.id, g.subject_type, g.subject_id, g.role,
               CASE
                 WHEN g.subject_type = 'user' THEN COALESCE(u.display_name, u.email, g.subject_id)
                 ELSE COALESCE(t.name, g.subject_id)
               END AS subject_name
        FROM project_access_grants g
        LEFT JOIN users u ON g.subject_type = 'user' AND u.id = g.subject_id
        LEFT JOIN project_teams t ON g.subject_type = 'team' AND t.id = g.subject_id
        WHERE g.app_id = ? AND g.project_id = ? AND g.deleted_at IS NULL
        ORDER BY g.subject_type, subject_name
        """,
        (app_id, project_id),
    ).fetchall()
    return [dict(row) for row in rows]


def revoke_access(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    actor_id: str,
    subject_type: str,
    subject_id: str,
) -> None:
    _project(connection, app_id, project_id)
    connection.execute(
        """
        UPDATE project_access_grants
        SET deleted_at = ?, deleted_by = ?, updated_at = ?
        WHERE app_id = ? AND project_id = ? AND subject_type = ? AND subject_id = ?
          AND deleted_at IS NULL
        """,
        (now_iso(), actor_id, now_iso(), app_id, project_id, subject_type, subject_id),
    )


def _team_roles(
    connection: sqlite3.Connection, app_id: str, project_id: str, user_id: str
) -> list[str]:
    rows = connection.execute(
        """
        SELECT g.role
        FROM project_access_grants g
        JOIN project_team_members m
          ON m.team_id = g.subject_id AND m.app_id = g.app_id
        WHERE g.app_id = ? AND g.project_id = ? AND g.subject_type = 'team'
          AND g.deleted_at IS NULL AND m.user_id = ? AND m.deleted_at IS NULL
        """,
        (app_id, project_id, user_id),
    ).fetchall()
    return [str(row["role"]) for row in rows]


def effective_role(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    user_id: str,
    app_role: str = "",
) -> str | None:
    _project(connection, app_id, project_id)
    if app_role in ADMIN_APP_ROLES:
        return "owner"
    direct = connection.execute(
        """
        SELECT role FROM project_access_grants
        WHERE app_id = ? AND project_id = ? AND subject_type = 'user' AND subject_id = ?
          AND deleted_at IS NULL
        """,
        (app_id, project_id, user_id),
    ).fetchone()
    roles = _team_roles(connection, app_id, project_id, user_id)
    if direct:
        roles.append(str(direct["role"]))
    if not roles:
        return None
    return min(roles, key=lambda role: ROLE_RANK.get(role, len(ROLE_RANK)))


def can_access_project(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    user_id: str,
    app_role: str = "",
    minimum: str = "viewer",
) -> bool:
    role = effective_role(connection, app_id, project_id, user_id, app_role)
    if role is None:
        return False
    return ROLE_RANK.get(role, len(ROLE_RANK)) <= ROLE_RANK[minimum]


def require_project_role(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    user_id: str,
    minimum: str = "viewer",
    app_role: str = "",
) -> str:
    role = effective_role(connection, app_id, project_id, user_id, app_role)
    if role is None:
        raise ApiError("not_found", "Project not found", 404)
    if not can_access_project(connection, app_id, project_id, user_id, app_role, minimum):
        raise ApiError("forbidden", "Insufficient project access", 403)
    return role


def _task_rows(connection: sqlite3.Connection, app_id: str, project_id: str) -> list[sqlite3.Row]:
    return connection.execute(
        """
        SELECT * FROM project_tasks
        WHERE app_id = ? AND project_id = ? AND deleted_at IS NULL
        ORDER BY created_at, id
        """,
        (app_id, project_id),
    ).fetchall()


def _would_cycle(
    connection: sqlite3.Connection,
    app_id: str,
    task_id: str | None,
    parent_id: str | None,
) -> bool:
    seen: set[str] = set()
    current = parent_id
    while current:
        if current == task_id:
            return True
        if current in seen:
            return True
        seen.add(current)
        row = connection.execute(
            "SELECT parent_id FROM project_tasks WHERE id = ? AND app_id = ?",
            (current, app_id),
        ).fetchone()
        current = str(row["parent_id"]) if row and row["parent_id"] else None
    return False


def create_task(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    actor_id: str,
    title: str,
    *,
    parent_id: str | None = None,
    milestone_id: str | None = None,
    due_on: str | None = None,
    priority: str = "normal",
    app_role: str = "",
) -> dict[str, Any]:
    require_project_role(connection, app_id, project_id, actor_id, "editor", app_role)
    title = title.strip()
    if not title:
        raise ApiError("validation_error", "Title is required", 422, {"field": "title"})
    if priority not in {"normal", "high", "critical"}:
        raise ApiError("validation_error", "Invalid priority", 422, {"field": "priority"})
    if parent_id:
        parent = connection.execute(
            """
            SELECT id FROM project_tasks
            WHERE id = ? AND app_id = ? AND project_id = ? AND deleted_at IS NULL
            """,
            (parent_id, app_id, project_id),
        ).fetchone()
        if parent is None:
            raise ApiError("validation_error", "Parent task must belong to the project", 422)
    if milestone_id:
        milestone = connection.execute(
            """
            SELECT id FROM project_milestones
            WHERE id = ? AND app_id = ? AND project_id = ? AND deleted_at IS NULL
            """,
            (milestone_id, app_id, project_id),
        ).fetchone()
        if milestone is None:
            raise ApiError("validation_error", "Milestone must belong to the project", 422)
    task_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO project_tasks
            (id, app_id, project_id, milestone_id, parent_id, title, status, priority,
             created_on, due_on, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?)
        """,
        (
            task_id,
            app_id,
            project_id,
            milestone_id,
            parent_id,
            title,
            priority,
            now[:10],
            due_on,
            actor_id,
            now,
            now,
        ),
    )
    return dict(
        connection.execute("SELECT * FROM project_tasks WHERE id = ?", (task_id,)).fetchone()
    )


def set_task_parent(
    connection: sqlite3.Connection,
    app_id: str,
    task_id: str,
    parent_id: str | None,
    actor_id: str,
    app_role: str = "",
) -> dict[str, Any]:
    task = connection.execute(
        "SELECT * FROM project_tasks WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (task_id, app_id),
    ).fetchone()
    if task is None:
        raise ApiError("not_found", "Task not found", 404)
    require_project_role(connection, app_id, str(task["project_id"]), actor_id, "editor", app_role)
    if parent_id:
        parent = connection.execute(
            """
            SELECT id FROM project_tasks
            WHERE id = ? AND app_id = ? AND project_id = ? AND deleted_at IS NULL
            """,
            (parent_id, app_id, task["project_id"]),
        ).fetchone()
        if parent is None:
            raise ApiError("validation_error", "Parent task must belong to the project", 422)
        if _would_cycle(connection, app_id, task_id, parent_id):
            raise ApiError("validation_error", "Task hierarchy cannot contain a cycle", 422)
    connection.execute(
        "UPDATE project_tasks SET parent_id = ?, updated_at = ? WHERE id = ?",
        (parent_id, now_iso(), task_id),
    )
    return dict(
        connection.execute("SELECT * FROM project_tasks WHERE id = ?", (task_id,)).fetchone()
    )


def set_task_status(
    connection: sqlite3.Connection,
    app_id: str,
    task_id: str,
    status: str,
    actor_id: str,
    app_role: str = "",
) -> dict[str, Any]:
    if status not in {"open", "started", "finished", "canceled"}:
        raise ApiError("validation_error", "Invalid task status", 422, {"field": "status"})
    task = connection.execute(
        "SELECT * FROM project_tasks WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (task_id, app_id),
    ).fetchone()
    if task is None:
        raise ApiError("not_found", "Task not found", 404)
    require_project_role(connection, app_id, str(task["project_id"]), actor_id, "editor", app_role)
    now = now_iso()
    closed_on = task["closed_on"]
    if status in {"finished", "canceled"} and not closed_on:
        closed_on = now[:10]
    elif status in {"open", "started"}:
        closed_on = None
    connection.execute(
        "UPDATE project_tasks SET status = ?, closed_on = ?, updated_at = ? WHERE id = ?",
        (status, closed_on, now, task_id),
    )
    return dict(
        connection.execute("SELECT * FROM project_tasks WHERE id = ?", (task_id,)).fetchone()
    )


def _use_task_block_progress(connection: sqlite3.Connection, app_id: str) -> bool:
    settings, _declared = get_app_settings(connection, app_id)
    return bool(settings.get("task_block_progress", True))


def _checklist_progress(
    connection: sqlite3.Connection, app_id: str, project_id: str
) -> dict[str, tuple[int, int]]:
    rows = connection.execute(
        """
        SELECT l.task_id, b.properties_json
        FROM project_task_blocks l
        JOIN project_tasks t ON t.id = l.task_id AND t.app_id = l.app_id
        JOIN blocks b ON b.id = l.block_id AND b.app_id = l.app_id
        WHERE l.app_id = ? AND t.project_id = ? AND l.link_kind = 'checklist'
          AND t.deleted_at IS NULL AND b.deleted_at IS NULL
        """,
        (app_id, project_id),
    ).fetchall()
    counts: dict[str, tuple[int, int]] = {}
    for row in rows:
        try:
            properties = json.loads(row["properties_json"] or "{}")
        except (TypeError, ValueError):
            properties = {}
        finished, total = counts.get(str(row["task_id"]), (0, 0))
        counts[str(row["task_id"])] = (
            finished + (1 if properties.get("checked") else 0),
            total + 1,
        )
    return counts


def task_progress_map(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    *,
    use_task_blocks: bool | None = None,
) -> dict[str, float | None]:
    """Return leaf-completion ratios; canceled tasks have no progress."""
    rows = _task_rows(connection, app_id, project_id)
    tasks = {str(row["id"]): row for row in rows}
    children: dict[str, list[str]] = {task_id: [] for task_id in tasks}
    for task_id, task in tasks.items():
        parent_id = str(task["parent_id"]) if task["parent_id"] else None
        if parent_id and parent_id in children:
            children[parent_id].append(task_id)
    block_progress = (
        _use_task_block_progress(connection, app_id)
        if use_task_blocks is None
        else use_task_blocks
    )
    block_counts = _checklist_progress(connection, app_id, project_id) if block_progress else {}
    memo: dict[str, list[float]] = {}
    visiting: set[str] = set()

    def leaf_values(task_id: str) -> list[float]:
        if task_id in memo:
            return memo[task_id]
        if task_id in visiting:
            return []
        visiting.add(task_id)
        task = tasks[task_id]
        if task["status"] == "canceled":
            values: list[float] = []
        else:
            child_ids = children[task_id]
            if child_ids:
                values = []
                for child_id in child_ids:
                    values.extend(leaf_values(child_id))
            else:
                counts = block_counts.get(task_id)
                if counts and counts[1] > 0:
                    values = [counts[0] / counts[1]]
                else:
                    values = [1.0 if task["status"] == "finished" else 0.0]
        visiting.remove(task_id)
        memo[task_id] = values
        return values

    result: dict[str, float | None] = {}
    for task_id in tasks:
        values = leaf_values(task_id)
        if not values:
            result[task_id] = None if tasks[task_id]["status"] == "canceled" else 0.0
        else:
            result[task_id] = sum(values) / len(values)
    return result


def lookup_tasks(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    user_id: str,
    query: str,
    *,
    limit: int = 10,
    app_role: str = "",
) -> list[dict[str, Any]]:
    require_project_role(connection, app_id, project_id, user_id, "viewer", app_role)
    text = query.strip()
    if not text:
        return []
    rows = connection.execute(
        """
        SELECT id, project_id, title, status, due_on
        FROM project_tasks
        WHERE app_id = ? AND project_id = ? AND deleted_at IS NULL
          AND instr(lower(title), lower(?)) > 0
        ORDER BY CASE status WHEN 'open' THEN 0 WHEN 'started' THEN 1 ELSE 2 END, due_on, title
        LIMIT ?
        """,
        (app_id, project_id, text, max(1, min(limit, 25))),
    ).fetchall()
    return [dict(row) for row in rows]


def link_task_block(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    actor_id: str,
    block_id: str,
    *,
    task_id: str | None = None,
    link_kind: str = "reference",
    create_title: str | None = None,
    protocol_id: str | None = None,
    app_role: str = "",
) -> dict[str, Any]:
    require_project_role(connection, app_id, project_id, actor_id, "editor", app_role)
    if protocol_id:
        require_protocol(connection, app_id, protocol_id, project_id, actor_id, app_role)
    if link_kind not in {"reference", "checklist"}:
        raise ApiError("validation_error", "Invalid task block link kind", 422)
    block = connection.execute(
        "SELECT * FROM blocks WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (block_id, app_id),
    ).fetchone()
    if block is None or block["type"] != "task":
        raise ApiError("not_found", "Task block not found", 404)
    existing = connection.execute(
        "SELECT * FROM project_task_blocks WHERE app_id = ? AND block_id = ?",
        (app_id, block_id),
    ).fetchone()
    if existing:
        task = connection.execute(
            "SELECT * FROM project_tasks WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
            (existing["task_id"], app_id),
        ).fetchone()
        if task is not None and protocol_id:
            connection.execute(
                """
                INSERT OR IGNORE INTO project_task_protocols
                    (id, app_id, task_id, protocol_id, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (new_id(), app_id, task["id"], protocol_id, now_iso()),
            )
        return {"link": dict(existing), "task": dict(task) if task else None}
    if task_id is not None:
        task = connection.execute(
            """
            SELECT * FROM project_tasks
            WHERE id = ? AND app_id = ? AND project_id = ? AND deleted_at IS NULL
            """,
            (task_id, app_id, project_id),
        ).fetchone()
        if task is None:
            raise ApiError("validation_error", "Task must belong to the project", 422)
    elif link_kind == "checklist":
        raise ApiError("validation_error", "Checklist blocks require a task", 422)
    else:
        title = (create_title or str(block["text"] or "")).strip()
        if not title:
            raise ApiError("validation_error", "Task block text is required", 422)
        task_dict = create_task(
            connection, app_id, project_id, actor_id, title, app_role=app_role
        )
        task = connection.execute(
            "SELECT * FROM project_tasks WHERE id = ?", (task_dict["id"],)
        ).fetchone()
    now = now_iso()
    link_id = new_id()
    try:
        connection.execute(
            """
            INSERT INTO project_task_blocks
                (id, app_id, task_id, block_id, link_kind, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (link_id, app_id, task["id"], block_id, link_kind, actor_id, now),
        )
    except sqlite3.IntegrityError:
        existing = connection.execute(
            "SELECT * FROM project_task_blocks WHERE app_id = ? AND block_id = ?",
            (app_id, block_id),
        ).fetchone()
        return {"link": dict(existing), "task": dict(task)}
    if protocol_id:
        connection.execute(
            """
            INSERT OR IGNORE INTO project_task_protocols
                (id, app_id, task_id, protocol_id, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (new_id(), app_id, task["id"], protocol_id, now),
        )
    return {
        "link": {
            "id": link_id,
            "task_id": task["id"],
            "block_id": block_id,
            "link_kind": link_kind,
        },
        "task": dict(task),
    }


def _parse_datetime(value: str, tz_name: str) -> tuple[str, str]:
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        zone = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        zone = timezone.utc
        tz_name = "UTC"
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=zone)
    utc = parsed.astimezone(timezone.utc)
    return utc.isoformat(), tz_name


def create_protocol(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    actor_id: str,
    title: str,
    starts_at: str,
    ends_at: str,
    timezone: str = "UTC",
    *,
    app_role: str = "",
) -> dict[str, Any]:
    from polyglav_pages import services as pages

    require_project_role(connection, app_id, project_id, actor_id, "editor", app_role)
    title = title.strip()
    if not title:
        raise ApiError("validation_error", "Title is required", 422, {"field": "title"})
    if not starts_at or not ends_at:
        raise ApiError("validation_error", "Start and end are required", 422)
    try:
        start_utc, zone_name = _parse_datetime(starts_at, timezone or "UTC")
        end_utc, _zone = _parse_datetime(ends_at, timezone or "UTC")
    except ValueError:
        raise ApiError("validation_error", "Invalid protocol time", 422) from None
    if end_utc <= start_utc:
        raise ApiError("validation_error", "Protocol end must follow start", 422)
    page = pages.create_page(connection, app_id, actor_id, title, kind="protocol")
    protocol_id = new_id()
    now = now_iso()
    previous = connection.execute(
        """
        SELECT p.id FROM project_protocols p
        JOIN project_protocol_projects pp ON pp.protocol_id = p.id AND pp.app_id = p.app_id
        WHERE p.app_id = ? AND pp.project_id = ? AND p.deleted_at IS NULL
          AND p.starts_at <= ?
        ORDER BY p.starts_at DESC, p.id LIMIT 1
        """,
        (app_id, project_id, start_utc),
    ).fetchone()
    previous_id = str(previous["id"]) if previous else None
    connection.execute(
        """
        INSERT INTO project_protocols
            (id, app_id, page_id, title, starts_at, ends_at, timezone, status,
             previous_protocol_id, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'created', ?, ?, ?, ?)
        """,
        (
            protocol_id,
            app_id,
            page["id"],
            title,
            start_utc,
            end_utc,
            zone_name,
            previous_id,
            actor_id,
            now,
            now,
        ),
    )
    connection.execute(
        """
        INSERT INTO project_protocol_projects (id, app_id, protocol_id, project_id, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (new_id(), app_id, protocol_id, project_id, now),
    )
    if previous_id:
        connection.execute(
            """
            UPDATE project_protocols
            SET next_protocol_id = ?, updated_at = ?
            WHERE id = ? AND app_id = ?
            """,
            (protocol_id, now, previous_id, app_id),
        )
    return require_protocol(connection, app_id, protocol_id, project_id, actor_id, app_role)


def require_protocol(
    connection: sqlite3.Connection,
    app_id: str,
    protocol_id: str,
    project_id: str,
    user_id: str,
    app_role: str = "",
) -> dict[str, Any]:
    require_project_role(connection, app_id, project_id, user_id, "viewer", app_role)
    row = connection.execute(
        """
        SELECT p.* FROM project_protocols p
        JOIN project_protocol_projects pp ON pp.protocol_id = p.id AND pp.app_id = p.app_id
        WHERE p.id = ? AND p.app_id = ? AND pp.project_id = ? AND p.deleted_at IS NULL
        """,
        (protocol_id, app_id, project_id),
    ).fetchone()
    if row is None:
        raise ApiError("not_found", "Protocol not found", 404)
    return dict(row)


def list_protocols(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    user_id: str,
    app_role: str = "",
) -> list[dict[str, Any]]:
    require_project_role(connection, app_id, project_id, user_id, "viewer", app_role)
    rows = connection.execute(
        """
        SELECT p.* FROM project_protocols p
        JOIN project_protocol_projects pp ON pp.protocol_id = p.id AND pp.app_id = p.app_id
        WHERE p.app_id = ? AND pp.project_id = ? AND p.deleted_at IS NULL
        ORDER BY p.starts_at DESC
        """,
        (app_id, project_id),
    ).fetchall()
    return [dict(row) for row in rows]


def create_project_page(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    title: str,
    *,
    project_id: str | None = None,
    kind: str = "document",
    app_role: str = "",
) -> dict[str, Any]:
    from polyglav_pages import services as pages

    title = title.strip()
    if not title:
        raise ApiError("validation_error", "Title is required", 422, {"field": "title"})
    if kind not in {"document", "note"}:
        raise ApiError("validation_error", "Invalid page kind", 422)
    if project_id:
        require_project_role(connection, app_id, project_id, actor_id, "editor", app_role)
    elif kind == "document":
        raise ApiError("validation_error", "Documents require a project", 422)
    page = pages.create_page(connection, app_id, actor_id, title, kind=kind)
    link_id = new_id()
    connection.execute(
        """
        INSERT INTO project_pages
            (id, app_id, project_id, page_id, kind, created_by, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (link_id, app_id, project_id, page["id"], kind, actor_id, now_iso()),
    )
    return {"id": link_id, "page_id": page["id"], "title": page["title"], "kind": kind}


def list_project_pages(
    connection: sqlite3.Connection,
    app_id: str,
    kind: str,
    project_id: str | None = None,
) -> list[dict[str, Any]]:
    if project_id:
        rows = connection.execute(
            """
            SELECT pp.page_id, pp.kind, p.title, p.updated_at
            FROM project_pages pp
            JOIN pages p ON p.id = pp.page_id AND p.app_id = pp.app_id
            WHERE pp.app_id = ? AND pp.project_id = ? AND pp.kind = ?
              AND pp.deleted_at IS NULL AND p.deleted_at IS NULL
            ORDER BY p.updated_at DESC
            """,
            (app_id, project_id, kind),
        ).fetchall()
    else:
        rows = connection.execute(
            """
            SELECT pp.page_id, pp.kind, p.title, p.updated_at
            FROM project_pages pp
            JOIN pages p ON p.id = pp.page_id AND p.app_id = pp.app_id
            WHERE pp.app_id = ? AND pp.project_id IS NULL AND pp.kind = ?
              AND pp.deleted_at IS NULL AND p.deleted_at IS NULL
            ORDER BY p.updated_at DESC
            """,
            (app_id, kind),
        ).fetchall()
    return [dict(row) for row in rows]


def require_project_page(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    kind: str,
    *,
    project_id: str | None = None,
) -> dict[str, Any]:
    if project_id:
        row = connection.execute(
            """
            SELECT pp.*, p.title FROM project_pages pp
            JOIN pages p ON p.id = pp.page_id AND p.app_id = pp.app_id
            WHERE pp.app_id = ? AND pp.page_id = ? AND pp.kind = ?
              AND pp.project_id = ? AND pp.deleted_at IS NULL AND p.deleted_at IS NULL
            """,
            (app_id, page_id, kind, project_id),
        ).fetchone()
    else:
        row = connection.execute(
            """
            SELECT pp.*, p.title FROM project_pages pp
            JOIN pages p ON p.id = pp.page_id AND p.app_id = pp.app_id
            WHERE pp.app_id = ? AND pp.page_id = ? AND pp.kind = ?
              AND pp.project_id IS NULL AND pp.deleted_at IS NULL AND p.deleted_at IS NULL
            """,
            (app_id, page_id, kind),
        ).fetchone()
    if row is None:
        raise ApiError("not_found", "Page not found", 404)
    return dict(row)


CUSTOM_ENTITY_TABLES = {
    "project": "project_projects",
    "task": "project_tasks",
    "milestone": "project_milestones",
    "protocol": "project_protocols",
    "person": "project_people",
    "company": "project_companies",
}


def add_custom_field(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    entity_type: str,
    name: str,
    field_type: str = "text",
    *,
    options: list[str] | None = None,
) -> dict[str, Any]:
    from polyglav_databases import services as databases

    if entity_type not in CUSTOM_ENTITY_TABLES:
        raise ApiError("validation_error", "Unsupported custom field entity", 422)
    schema = connection.execute(
        "SELECT * FROM project_custom_schemas WHERE app_id = ? AND entity_type = ?",
        (app_id, entity_type),
    ).fetchone()
    if schema is None:
        database = databases.create_database(
            connection, app_id, actor_id, f"{entity_type.title()} fields",
            description="Managed custom fields for Projects records.",
        )
        database_id = database["id"]
        connection.execute(
            """
            INSERT INTO project_custom_schemas
                (id, app_id, entity_type, database_id, created_by, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (new_id(), app_id, entity_type, database_id, actor_id, now_iso()),
        )
    else:
        database_id = str(schema["database_id"])
    config = {"options": options} if field_type in {"select", "multi_select"} and options else None
    if schema is not None:
        connection.execute(
            "UPDATE databases SET schema_locked = 0 WHERE id = ? AND app_id = ?",
            (database_id, app_id),
        )
    attribute = databases.create_attribute(
        connection, app_id, database_id, name, field_type, config=config
    )
    connection.execute(
        "UPDATE databases SET schema_locked = 1, updated_at = ? WHERE id = ? AND app_id = ?",
        (now_iso(), database_id, app_id),
    )
    return attribute


def list_custom_fields(
    connection: sqlite3.Connection, app_id: str, entity_type: str
) -> list[dict[str, Any]]:
    from polyglav_databases import services as databases

    if entity_type not in CUSTOM_ENTITY_TABLES:
        raise ApiError("validation_error", "Unsupported custom field entity", 422)
    schema = connection.execute(
        "SELECT * FROM project_custom_schemas WHERE app_id = ? AND entity_type = ?",
        (app_id, entity_type),
    ).fetchone()
    if schema is None:
        return []
    return databases.list_attributes(connection, app_id, str(schema["database_id"]))


def set_custom_field_value(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    entity_type: str,
    entity_id: str,
    values: dict[str, Any],
) -> dict[str, Any]:
    from polyglav_databases import services as databases

    table = CUSTOM_ENTITY_TABLES.get(entity_type)
    if table is None:
        raise ApiError("validation_error", "Unsupported custom field entity", 422)
    entity = connection.execute(
        f"SELECT id, title FROM {table} WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (entity_id, app_id),
    ).fetchone()
    if entity is None:
        raise ApiError("not_found", "Project record not found", 404)
    schema = connection.execute(
        "SELECT * FROM project_custom_schemas WHERE app_id = ? AND entity_type = ?",
        (app_id, entity_type),
    ).fetchone()
    if schema is None:
        raise ApiError("not_found", "Custom fields are not defined", 404)
    link = connection.execute(
        "SELECT * FROM project_custom_links WHERE app_id = ? AND entity_type = ? AND entity_id = ?",
        (app_id, entity_type, entity_id),
    ).fetchone()
    database_id = str(schema["database_id"])
    if link is None:
        record = databases.create_record(
            connection, app_id, database_id, actor_id, str(entity["title"]), values=values
        )
        connection.execute(
            """
            INSERT INTO project_custom_links
                (id, app_id, entity_type, entity_id, record_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (new_id(), app_id, entity_type, entity_id, record["id"], now_iso()),
        )
        return record
    record = databases.update_record(
        connection,
        app_id,
        str(link["record_id"]),
        actor_id,
        title=str(entity["title"]),
        values=values,
    )
    return record


def create_company(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    name: str,
    *,
    url: str = "",
    kind: str = "company",
    location_id: str | None = None,
) -> dict[str, Any]:
    name = name.strip()
    if not name:
        raise ApiError("validation_error", "Name is required", 422, {"field": "name"})
    if kind not in {"company", "organization"}:
        raise ApiError("validation_error", "Invalid company type", 422, {"field": "kind"})
    if location_id:
        _require_location(connection, app_id, location_id)
    company_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO project_companies
            (id, app_id, name, url, kind, location_id, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (company_id, app_id, name, url.strip(), kind, location_id, actor_id, now, now),
    )
    return dict(
        connection.execute("SELECT * FROM project_companies WHERE id = ?", (company_id,)).fetchone()
    )


def _require_location(
    connection: sqlite3.Connection, app_id: str, location_id: str
) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM project_locations WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (location_id, app_id),
    ).fetchone()
    if row is None:
        raise ApiError("validation_error", "Location not found", 422)
    return row


def create_location(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    name: str,
    *,
    kind: str = "location",
    url: str = "",
    parent_id: str | None = None,
    company_id: str | None = None,
) -> dict[str, Any]:
    name = name.strip()
    if not name:
        raise ApiError("validation_error", "Name is required", 422, {"field": "name"})
    if kind not in {"location", "online"}:
        raise ApiError("validation_error", "Invalid location type", 422, {"field": "kind"})
    if kind == "online" and not url.strip():
        raise ApiError("validation_error", "Online locations require a URL", 422, {"field": "url"})
    if parent_id:
        _require_location(connection, app_id, parent_id)
    if company_id:
        company = connection.execute(
            "SELECT id FROM project_companies WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
            (company_id, app_id),
        ).fetchone()
        if company is None:
            raise ApiError("validation_error", "Company not found", 422)
    location_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO project_locations
            (id, app_id, name, kind, url, parent_id, company_id, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (location_id, app_id, name, kind, url.strip(), parent_id, company_id, actor_id, now, now),
    )
    return dict(
        connection.execute(
            "SELECT * FROM project_locations WHERE id = ?", (location_id,)
        ).fetchone()
    )


def create_person(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    name: str,
    *,
    email: str = "",
    kind: str = "external",
    company_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    name = name.strip()
    if not name:
        raise ApiError("validation_error", "Name is required", 422, {"field": "name"})
    if kind not in {"internal", "group", "external"}:
        raise ApiError("validation_error", "Invalid person type", 422, {"field": "kind"})
    if company_id:
        company = connection.execute(
            "SELECT id FROM project_companies WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
            (company_id, app_id),
        ).fetchone()
        if company is None:
            raise ApiError("validation_error", "Company not found", 422)
    if user_id:
        user = connection.execute("SELECT id FROM users WHERE id = ?", (user_id,)).fetchone()
        if user is None:
            raise ApiError("validation_error", "User not found", 422)
        existing = connection.execute(
            "SELECT id FROM project_people WHERE app_id = ? AND user_id = ? AND deleted_at IS NULL",
            (app_id, user_id),
        ).fetchone()
        if existing:
            raise ApiError("conflict", "This user is already linked to a person", 409)
    person_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO project_people
            (id, app_id, name, email, kind, company_id, user_id, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            person_id,
            app_id,
            name,
            email.strip(),
            kind,
            company_id,
            user_id,
            actor_id,
            now,
            now,
        ),
    )
    return dict(
        connection.execute("SELECT * FROM project_people WHERE id = ?", (person_id,)).fetchone()
    )


def list_directory(connection: sqlite3.Connection, app_id: str) -> dict[str, list[dict[str, Any]]]:
    def rows(table: str, order: str) -> list[dict[str, Any]]:
        found = connection.execute(
            f"SELECT * FROM {table} WHERE app_id = ? AND deleted_at IS NULL ORDER BY {order}",
            (app_id,),
        ).fetchall()
        return [dict(row) for row in found]

    return {
        "people": rows("project_people", "name, id"),
        "companies": rows("project_companies", "name, id"),
        "locations": rows("project_locations", "name, id"),
    }


def task_block_link(
    connection: sqlite3.Connection,
    app_id: str,
    block_id: str,
    user_id: str,
    app_role: str = "",
) -> dict[str, Any] | None:
    row = connection.execute(
        """
        SELECT l.*, t.project_id, t.status, t.title
        FROM project_task_blocks l
        JOIN project_tasks t ON t.id = l.task_id AND t.app_id = l.app_id
        JOIN blocks b ON b.id = l.block_id AND b.app_id = l.app_id
        WHERE l.app_id = ? AND l.block_id = ?
          AND t.deleted_at IS NULL AND b.deleted_at IS NULL
        """,
        (app_id, block_id),
    ).fetchone()
    if row is None:
        return None
    require_project_role(connection, app_id, str(row["project_id"]), user_id, "viewer", app_role)
    return dict(row)


def calendar_events(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    app_role: str = "",
) -> list[dict[str, Any]]:
    projects = list_projects(connection, app_id, user_id, app_role)
    events: list[dict[str, Any]] = []
    for project in projects:
        project_id = str(project["id"])
        for task in connection.execute(
            """
            SELECT id, title, due_on FROM project_tasks
            WHERE app_id = ? AND project_id = ? AND due_on IS NOT NULL AND deleted_at IS NULL
              AND status != 'canceled'
            """,
            (app_id, project_id),
        ):
            events.append(
                {
                    "kind": "task",
                    "date": task["due_on"],
                    "end": None,
                    "title": task["title"],
                    "project_id": project_id,
                    "project_title": project["title"],
                    "timezone": None,
                    "id": task["id"],
                }
            )
        for milestone in connection.execute(
            """
            SELECT id, title, due_on FROM project_milestones
            WHERE app_id = ? AND project_id = ? AND due_on IS NOT NULL AND deleted_at IS NULL
            """,
            (app_id, project_id),
        ):
            events.append(
                {
                    "kind": "milestone",
                    "date": milestone["due_on"],
                    "end": None,
                    "title": milestone["title"],
                    "project_id": project_id,
                    "project_title": project["title"],
                    "timezone": None,
                    "id": milestone["id"],
                }
            )
        for protocol in connection.execute(
            """
            SELECT p.id, p.title, p.starts_at, p.ends_at, p.timezone
            FROM project_protocols p
            JOIN project_protocol_projects pp ON pp.protocol_id = p.id AND pp.app_id = p.app_id
            WHERE p.app_id = ? AND pp.project_id = ? AND p.deleted_at IS NULL
            """,
            (app_id, project_id),
        ):
            from datetime import datetime
            from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

            try:
                zone = ZoneInfo(str(protocol["timezone"]))
            except ZoneInfoNotFoundError:
                zone = None
            start = datetime.fromisoformat(str(protocol["starts_at"]))
            end = datetime.fromisoformat(str(protocol["ends_at"]))
            if zone is not None:
                start = start.astimezone(zone)
                end = end.astimezone(zone)
            events.append(
                {
                    "kind": "protocol",
                    "date": start.date().isoformat(),
                    "end": end.date().isoformat(),
                    "title": protocol["title"],
                    "project_id": project_id,
                    "project_title": project["title"],
                    "timezone": protocol["timezone"],
                    "id": protocol["id"],
                }
            )
    return sorted(events, key=lambda item: (str(item["date"]), str(item["title"])))


def project_progress(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    *,
    use_task_blocks: bool | None = None,
) -> float | None:
    _project(connection, app_id, project_id)
    rows = _task_rows(connection, app_id, project_id)
    if not rows:
        return 0.0
    progress = task_progress_map(
        connection, app_id, project_id, use_task_blocks=use_task_blocks
    )
    parent_ids = {str(row["parent_id"]) for row in rows if row["parent_id"]}
    leaves = [
        progress[str(row["id"])]
        for row in rows
        if str(row["id"]) not in parent_ids and progress[str(row["id"])] is not None
    ]
    return sum(leaves) / len(leaves) if leaves else 0.0
