from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from typing import Any

from ..errors import ApiError
from .clock import new_id, now_iso

ROLES = ("owner", "admin", "member", "guest")
JOIN_POLICIES = ("invite_only", "open")
_DEFINITION_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")


def validate_definition_key(value: Any) -> str:
    key = str(value or "").strip()
    if not _DEFINITION_KEY_RE.fullmatch(key):
        raise ApiError(
            "validation_error",
            "Definition key must be 2 to 64 lowercase letters, digits, or dashes",
            422,
            {"field": "definition_key"},
        )
    return key


def validate_app_name(value: Any) -> str:
    name = str(value or "").strip()
    if not name or len(name) > 80:
        raise ApiError(
            "validation_error",
            "App name must be 1 to 80 characters",
            422,
            {"field": "name"},
        )
    return name


def validate_slug(value: Any) -> str:
    slug = str(value or "").strip().lower()
    if not _SLUG_RE.fullmatch(slug):
        raise ApiError(
            "validation_error",
            "Slug must be 3 to 63 lowercase letters, digits, or dashes",
            422,
            {"field": "slug"},
        )
    return slug


def validate_description(value: Any) -> str:
    description = str(value or "").strip()
    if len(description) > 1000:
        raise ApiError(
            "validation_error",
            "Description must be at most 1000 characters",
            422,
            {"field": "description"},
        )
    return description


def validate_join_policy(value: Any) -> str:
    policy = str(value or "").strip()
    if policy not in JOIN_POLICIES:
        raise ApiError(
            "validation_error",
            "Join policy must be invite_only or open",
            422,
            {"field": "join_policy"},
        )
    return policy


def validate_install_origin(value: Any) -> str:
    origin = str(value or "").strip()
    if origin not in ("catalog", "archive"):
        raise ApiError(
            "validation_error",
            "Install origin must be catalog or archive",
            422,
            {"field": "install_origin"},
        )
    return origin


def validate_role(value: Any) -> str:
    role = str(value or "").strip()
    if role not in ROLES:
        raise ApiError(
            "validation_error",
            "Role must be owner, admin, member, or guest",
            422,
            {"field": "role"},
        )
    return role


def app_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    data = {
        "id": row["id"],
        "definition_key": row["definition_key"],
        "definition_version": row["definition_version"] if "definition_version" in row.keys() else "",
        "install_origin": row["install_origin"],
        "name": row["name"],
        "slug": row["slug"],
        "description": row["description"],
        "join_policy": row["join_policy"],
        "owner_id": row["owner_id"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    keys = row.keys()
    if "role" in keys:
        data["role"] = row["role"]
    if "member_count" in keys:
        data["member_count"] = int(row["member_count"] or 0)
    if "disabled_at" in keys:
        data["disabled"] = row["disabled_at"] is not None
    return data


def membership_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "app_id": row["app_id"],
        "user_id": row["user_id"],
        "role": row["role"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def get_app(
    connection: sqlite3.Connection,
    app_id: str,
    *,
    include_disabled: bool = False,
) -> sqlite3.Row | None:
    query = "SELECT * FROM apps WHERE id = ?"
    if not include_disabled:
        query += " AND disabled_at IS NULL"
    return connection.execute(query, (app_id,)).fetchone()


def require_app(
    connection: sqlite3.Connection,
    app_id: str,
    *,
    include_disabled: bool = False,
) -> sqlite3.Row:
    row = get_app(connection, app_id, include_disabled=include_disabled)
    if row is None:
        raise ApiError("not_found", "App not found", 404)
    return row


def get_app_by_slug(connection: sqlite3.Connection, slug: str) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM apps WHERE slug = ? AND disabled_at IS NULL",
        (slug.strip().lower(),),
    ).fetchone()


def get_app_by_definition(
    connection: sqlite3.Connection,
    definition_key: str,
) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM apps WHERE definition_key = ?",
        (definition_key.strip(),),
    ).fetchone()


def get_membership(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
) -> sqlite3.Row | None:
    return connection.execute(
        "SELECT * FROM memberships WHERE app_id = ? AND user_id = ?",
        (app_id, user_id),
    ).fetchone()


def install_app(
    connection: sqlite3.Connection,
    owner_id: str,
    definition: Mapping[str, Any],
    *,
    install_origin: str = "catalog",
) -> dict[str, Any]:
    """Install a packaged definition as an app instance.

    Callers supply trusted definition metadata from the package catalog or an
    archive. There is no user-composed app definition path.
    """
    definition_key = validate_definition_key(definition.get("key"))
    clean_name = validate_app_name(definition.get("name"))
    clean_slug = validate_slug(definition.get("slug"))
    clean_description = validate_description(definition.get("description", ""))
    clean_policy = validate_join_policy(definition.get("join_policy", "invite_only"))
    clean_origin = validate_install_origin(install_origin)
    definition_version = str(definition.get("version") or "")
    if get_app_by_definition(connection, definition_key) is not None:
        raise ApiError(
            "conflict",
            "This app definition is already installed",
            409,
            {"field": "definition_key"},
        )
    if connection.execute("SELECT 1 FROM apps WHERE slug = ?", (clean_slug,)).fetchone():
        raise ApiError(
            "conflict",
            "An app with this slug already exists",
            409,
            {"field": "slug"},
        )
    app_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO apps
            (id, definition_key, definition_version, install_origin, name, slug,
             description, join_policy, owner_id, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            app_id,
            definition_key,
            definition_version,
            clean_origin,
            clean_name,
            clean_slug,
            clean_description,
            clean_policy,
            owner_id,
            now,
            now,
        ),
    )
    connection.execute(
        """
        INSERT INTO memberships (app_id, user_id, role, created_at, updated_at)
        VALUES (?, ?, 'owner', ?, ?)
        """,
        (app_id, owner_id, now, now),
    )
    row = connection.execute(
        """
        SELECT apps.*, memberships.role AS role
        FROM apps
        JOIN memberships ON memberships.app_id = apps.id AND memberships.user_id = ?
        WHERE apps.id = ?
        """,
        (owner_id, app_id),
    ).fetchone()
    from ..extensions.catalog import replace_dependencies

    replace_dependencies(
        connection,
        "app",
        app_id,
        dict(definition.get("depends_on") or {}),
    )
    from .search import refresh_app_search_document

    refresh_app_search_document(connection, app_id)
    return app_dict(row) or {}


def install_from_catalog(
    connection: sqlite3.Connection,
    owner_id: str,
    definition_key: str,
) -> dict[str, Any]:
    from pathlib import Path

    from ..extensions.catalog import get_app_definition, get_package
    from ..extensions.dependencies import definition_diagnostics
    from ..migrations import MigrationError, package_migration_status

    definition = get_app_definition(connection, definition_key)
    if definition is None:
        raise ApiError("not_found", "App definition not found", 404)
    diagnostics = definition_diagnostics(connection, definition)
    if diagnostics:
        raise ApiError(
            "conflict",
            "App definition cannot be installed",
            409,
            {"diagnostics": diagnostics},
        )
    package = get_package(connection, definition["package_key"])
    if package is None:
        raise ApiError("conflict", "Owning package is not available", 409)
    migrations_path = str(package.get("migrations_path") or "").strip()
    directory = None
    if migrations_path:
        directory = Path(str(package["manifest_path"])).parent / migrations_path
    try:
        status = package_migration_status(
            connection,
            f"package:{package['key']}",
            directory,
        )
    except MigrationError as error:
        raise ApiError(
            "conflict",
            "Package migrations are invalid",
            409,
            {"diagnostics": [{"code": "migration_error", "message": str(error)}]},
        ) from error
    if status.pending or status.mismatches:
        raise ApiError(
            "conflict",
            "Package migrations are not ready",
            409,
            {
                "pending": list(status.pending),
                "mismatches": list(status.mismatches),
            },
        )
    return install_app(connection, owner_id, definition, install_origin="catalog")


def list_apps_for_user(connection: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT apps.*, memberships.role AS role,
               (SELECT COUNT(*) FROM memberships m WHERE m.app_id = apps.id) AS member_count
        FROM apps
        JOIN memberships ON memberships.app_id = apps.id AND memberships.user_id = ?
        WHERE apps.disabled_at IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM app_visibility
              WHERE app_visibility.app_id = apps.id
                AND app_visibility.user_id = ?
                AND app_visibility.visible = 0
          )
        ORDER BY apps.created_at ASC, apps.slug ASC
        """,
        (user_id, user_id),
    ).fetchall()
    return [app_dict(row) or {} for row in rows]


def list_disabled_apps_for_user(
    connection: sqlite3.Connection,
    user_id: str,
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT apps.*, memberships.role AS role,
               (SELECT COUNT(*) FROM memberships m WHERE m.app_id = apps.id) AS member_count
        FROM apps
        JOIN memberships ON memberships.app_id = apps.id AND memberships.user_id = ?
        WHERE apps.disabled_at IS NOT NULL
          AND memberships.role IN ('owner', 'admin')
        ORDER BY apps.created_at ASC, apps.slug ASC
        """,
        (user_id,),
    ).fetchall()
    return [app_dict(row) or {} for row in rows]


def list_unavailable_apps(
    connection: sqlite3.Connection,
    user_id: str,
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT apps.*,
               (SELECT COUNT(*) FROM memberships m WHERE m.app_id = apps.id) AS member_count
        FROM apps
        WHERE apps.disabled_at IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM memberships
              WHERE memberships.app_id = apps.id AND memberships.user_id = ?
          )
          AND NOT EXISTS (
              SELECT 1 FROM app_visibility
              WHERE app_visibility.app_id = apps.id
                AND app_visibility.user_id = ?
                AND app_visibility.visible = 0
          )
        ORDER BY apps.created_at ASC, apps.slug ASC
        """,
        (user_id, user_id),
    ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        data = app_dict(row) or {}
        for private_key in ("owner_id", "created_at", "updated_at", "install_origin"):
            data.pop(private_key, None)
        result.append(data)
    return result


def list_open_apps(connection: sqlite3.Connection, user_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT apps.*,
               (SELECT COUNT(*) FROM memberships m WHERE m.app_id = apps.id) AS member_count
        FROM apps
        WHERE apps.join_policy = 'open'
          AND apps.disabled_at IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM memberships
              WHERE memberships.app_id = apps.id AND memberships.user_id = ?
          )
          AND NOT EXISTS (
              SELECT 1 FROM app_visibility
              WHERE app_visibility.app_id = apps.id
                AND app_visibility.user_id = ?
                AND app_visibility.visible = 0
          )
        ORDER BY apps.created_at ASC, apps.slug ASC
        """,
        (user_id, user_id),
    ).fetchall()
    return [app_dict(row) or {} for row in rows]


def join_open_app(connection: sqlite3.Connection, app_id: str, user_id: str) -> dict[str, Any]:
    app_row = require_app(connection, app_id)
    if app_row["join_policy"] != "open":
        raise ApiError("forbidden", "This app requires an invitation or access request", 403)
    if get_membership(connection, app_id, user_id) is not None:
        raise ApiError("conflict", "You are already a member of this app", 409)
    now = now_iso()
    connection.execute(
        """
        INSERT INTO memberships (app_id, user_id, role, created_at, updated_at)
        VALUES (?, ?, 'member', ?, ?)
        """,
        (app_id, user_id, now, now),
    )
    row = connection.execute(
        """
        SELECT apps.*, memberships.role AS role
        FROM apps
        JOIN memberships ON memberships.app_id = apps.id AND memberships.user_id = ?
        WHERE apps.id = ?
        """,
        (user_id, app_id),
    ).fetchone()
    return app_dict(row) or {}


def _notify(
    connection: sqlite3.Connection,
    user_id: str,
    notification_type: str,
    title: str,
    *,
    app_id: str,
    actor_id: str,
    body: str = "",
    url: str = "",
    entity_type: str = "app",
    entity_id: str | None = None,
) -> None:
    from .notifications import create_notification

    create_notification(
        connection,
        user_id,
        notification_type,
        title,
        body=body,
        url=url,
        app_id=app_id,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id or app_id,
    )


def _notify_managers(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    notification_type: str,
    title: str,
    *,
    body: str = "",
    url: str = "",
    entity_type: str = "app",
    entity_id: str | None = None,
) -> None:
    rows = connection.execute(
        "SELECT user_id FROM memberships WHERE app_id = ? AND role IN ('owner', 'admin') ORDER BY user_id",
        (app_id,),
    ).fetchall()
    for row in rows:
        _notify(
            connection,
            row["user_id"],
            notification_type,
            title,
            app_id=app_id,
            actor_id=actor_id,
            body=body,
            url=url,
            entity_type=entity_type,
            entity_id=entity_id,
        )


def _notify_members(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    notification_type: str,
    title: str,
    *,
    body: str = "",
    url: str = "",
    entity_type: str = "app",
    entity_id: str | None = None,
) -> None:
    rows = connection.execute(
        "SELECT user_id FROM memberships WHERE app_id = ? ORDER BY user_id", (app_id,)
    ).fetchall()
    for row in rows:
        _notify(
            connection,
            row["user_id"],
            notification_type,
            title,
            app_id=app_id,
            actor_id=actor_id,
            body=body,
            url=url,
            entity_type=entity_type,
            entity_id=entity_id,
        )


def update_app(
    connection: sqlite3.Connection,
    app_id: str,
    *,
    description: Any = None,
    join_policy: Any = None,
    actor_id: str | None = None,
) -> dict[str, Any]:
    row = require_app(connection, app_id)
    clean_description = (
        row["description"] if description is None else validate_description(description)
    )
    clean_policy = row["join_policy"] if join_policy is None else validate_join_policy(join_policy)
    changed = (
        clean_description != row["description"] or clean_policy != row["join_policy"]
    )
    connection.execute(
        """
        UPDATE apps
        SET description = ?, join_policy = ?, updated_at = ?
        WHERE id = ?
        """,
        (clean_description, clean_policy, now_iso(), app_id),
    )
    if changed:
        _notify_members(
            connection,
            app_id,
            actor_id or str(row["owner_id"]),
            "app.updated",
            f"App settings changed for {row['name']}",
            body="Description or join policy was updated.",
            url=f"/a/{row['slug']}",
        )
    from .search import refresh_app_search_document

    refresh_app_search_document(connection, app_id)
    return app_dict(get_app(connection, app_id)) or {}

def disable_app(connection: sqlite3.Connection, app_id: str, actor_id: str) -> dict[str, Any]:
    row = require_app(connection, app_id)
    if row["disabled_at"] is None:
        connection.execute(
            "UPDATE apps SET disabled_at = ?, disabled_by = ?, updated_at = ? WHERE id = ?",
            (now_iso(), actor_id, now_iso(), app_id),
        )
        _notify_members(
            connection,
            app_id,
            actor_id,
            "app.disabled",
            f"{row['name']} was disabled",
            body="An administrator disabled this app. Existing data is preserved.",
            url="/apps",
        )
        from .search import refresh_app_search_document

        refresh_app_search_document(connection, app_id)
    return app_dict(require_app(connection, app_id, include_disabled=True)) or {}


def enable_app(connection: sqlite3.Connection, app_id: str, actor_id: str) -> dict[str, Any]:
    row = require_app(connection, app_id, include_disabled=True)
    if row["disabled_at"] is not None:
        connection.execute(
            "UPDATE apps SET disabled_at = NULL, disabled_by = NULL, updated_at = ? WHERE id = ?",
            (now_iso(), app_id),
        )
        _notify_members(
            connection,
            app_id,
            actor_id,
            "app.enabled",
            f"{row['name']} was enabled",
            url=f"/a/{row['slug']}",
        )
        from .search import refresh_app_search_document

        refresh_app_search_document(connection, app_id)
    updated = app_dict(require_app(connection, app_id)) or {}
    updated["disabled"] = False
    return updated


def member_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "user_id": row["user_id"],
        "email": row["email"],
        "display_name": row["display_name"],
        "role": row["role"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _member_row(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT memberships.app_id, memberships.user_id, memberships.role,
               memberships.created_at, memberships.updated_at,
               users.email, users.display_name
        FROM memberships
        JOIN users ON users.id = memberships.user_id
        WHERE memberships.app_id = ? AND memberships.user_id = ?
        """,
        (app_id, user_id),
    ).fetchone()


def list_members(connection: sqlite3.Connection, app_id: str) -> list[dict[str, Any]]:
    require_app(connection, app_id)
    rows = connection.execute(
        """
        SELECT memberships.app_id, memberships.user_id, memberships.role,
               memberships.created_at, memberships.updated_at,
               users.email, users.display_name
        FROM memberships
        JOIN users ON users.id = memberships.user_id
        WHERE memberships.app_id = ?
        ORDER BY memberships.created_at ASC, memberships.user_id ASC
        """,
        (app_id,),
    ).fetchall()
    return [member_dict(row) or {} for row in rows]


def owner_count(connection: sqlite3.Connection, app_id: str) -> int:
    return int(
        connection.execute(
            "SELECT COUNT(*) FROM memberships WHERE app_id = ? AND role = 'owner'",
            (app_id,),
        ).fetchone()[0]
    )


def update_member_role(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    user_id: str,
    new_role: Any,
) -> dict[str, Any]:
    require_app(connection, app_id)
    clean_role = validate_role(new_role)
    actor = get_membership(connection, app_id, actor_id)
    if actor is None:
        raise ApiError("forbidden", "You do not have access to this app", 403)
    target = get_membership(connection, app_id, user_id)
    if target is None:
        raise ApiError("not_found", "Member not found", 404)
    if actor_id == user_id:
        raise ApiError("conflict", "You cannot change your own role", 409)
    if actor["role"] != "owner" and (target["role"] == "owner" or clean_role == "owner"):
        raise ApiError("forbidden", "Only an owner can manage owner roles", 403)
    if target["role"] == "owner" and clean_role != "owner":
        if owner_count(connection, app_id) <= 1:
            raise ApiError("conflict", "An app needs at least one owner", 409)
    connection.execute(
        "UPDATE memberships SET role = ?, updated_at = ? WHERE app_id = ? AND user_id = ?",
        (clean_role, now_iso(), app_id, user_id),
    )
    app_row = require_app(connection, app_id)
    _notify(
        connection,
        user_id,
        "membership.role_updated",
        f"Your role in {app_row['name']} changed",
        app_id=app_id,
        actor_id=actor_id,
        body=f"Your role is now {clean_role}.",
        url=f"/a/{app_row['slug']}",
        entity_type="membership",
        entity_id=user_id,
    )
    return member_dict(_member_row(connection, app_id, user_id)) or {}


def remove_member(
    connection: sqlite3.Connection,
    app_id: str,
    actor_id: str,
    user_id: str,
) -> dict[str, Any]:
    require_app(connection, app_id)
    actor = get_membership(connection, app_id, actor_id)
    if actor is None:
        raise ApiError("forbidden", "You do not have access to this app", 403)
    target = _member_row(connection, app_id, user_id)
    if target is None:
        raise ApiError("not_found", "Member not found", 404)
    if actor_id == user_id:
        raise ApiError("conflict", "Use leave to remove yourself", 409)
    if actor["role"] != "owner" and target["role"] == "owner":
        raise ApiError("forbidden", "Only an owner can remove an owner", 403)
    if target["role"] == "owner" and owner_count(connection, app_id) <= 1:
        raise ApiError("conflict", "An app needs at least one owner", 409)
    connection.execute(
        "DELETE FROM memberships WHERE app_id = ? AND user_id = ?",
        (app_id, user_id),
    )
    app_row = require_app(connection, app_id)
    _notify(
        connection,
        user_id,
        "membership.removed",
        f"You were removed from {app_row['name']}",
        app_id=app_id,
        actor_id=actor_id,
        url="/apps",
        entity_type="membership",
        entity_id=user_id,
    )
    return member_dict(target) or {}


def leave_app(connection: sqlite3.Connection, app_id: str, user_id: str) -> dict[str, Any]:
    require_app(connection, app_id)
    membership = get_membership(connection, app_id, user_id)
    if membership is None:
        raise ApiError("not_found", "You are not a member of this app", 404)
    if membership["role"] == "owner" and owner_count(connection, app_id) <= 1:
        raise ApiError("conflict", "The last owner cannot leave the app", 409)
    connection.execute(
        "DELETE FROM memberships WHERE app_id = ? AND user_id = ?",
        (app_id, user_id),
    )
    app_row = require_app(connection, app_id)
    _notify_managers(
        connection,
        app_id,
        user_id,
        "membership.left",
        f"A member left {app_row['name']}",
        url=f"/a/{app_row['slug']}/access?tab=people",
        entity_type="membership",
        entity_id=user_id,
    )
    return {"ok": True, "app_id": app_id}
