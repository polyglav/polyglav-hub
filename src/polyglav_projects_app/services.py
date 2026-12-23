from __future__ import annotations

import sqlite3
from typing import Any

from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.errors import ApiError

PROJECT_ROLES = ("owner", "manager", "editor", "commenter", "viewer")
ROLE_RANK = {role: index for index, role in enumerate(PROJECT_ROLES)}
ADMIN_APP_ROLES = {"owner", "admin"}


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


def grant_access(
    connection: sqlite3.Connection,
    app_id: str,
    project_id: str,
    actor_id: str,
    subject_type: str,
    subject_id: str,
    role: str,
) -> None:
    _project(connection, app_id, project_id)
    _upsert_grant(connection, app_id, project_id, subject_type, subject_id, role, actor_id)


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
