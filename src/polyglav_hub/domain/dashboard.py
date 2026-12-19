from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any

from ..errors import ApiError
from .apps import list_apps_for_user
from .clock import now_iso

SPANS = (4, 6, 12)

BUILTIN_WIDGETS: tuple[dict[str, Any], ...] = (
    {
        "key": "continue",
        "title": "Continue",
        "description": "Installed apps you can open now.",
        "icon": "grid",
        "default_span": 6,
        "source": "kernel",
    },
    {
        "key": "access_requests",
        "title": "Needs attention",
        "description": "Pending access requests for apps you manage.",
        "icon": "shield",
        "default_span": 6,
        "source": "kernel",
    },
    {
        "key": "notifications",
        "title": "Notifications by app",
        "description": "Unread and total notifications grouped by app.",
        "icon": "bell",
        "default_span": 6,
        "source": "kernel",
    },
    {
        "key": "comments",
        "title": "Open comment threads",
        "description": "Recent top-level comments that are still open.",
        "icon": "message-circle",
        "default_span": 6,
        "source": "kernel",
    },
    {
        "key": "account",
        "title": "Account",
        "description": "Your profile, app roles, and shortcuts.",
        "icon": "user",
        "default_span": 4,
        "source": "kernel",
    },
)


def _metadata(raw: dict[str, Any], *, source: str) -> dict[str, Any] | None:
    key = str(raw.get("key") or "").strip()
    title = str(raw.get("title") or "").strip()
    if not key or not title:
        return None
    span = raw.get("default_span", 6)
    if span not in SPANS:
        span = 6
    return {
        "key": key,
        "title": title,
        "description": str(raw.get("description") or "").strip(),
        "icon": str(raw.get("icon") or "layers").strip(),
        "default_span": span,
        "source": source,
    }


def available_widgets(
    connection: sqlite3.Connection,
    *,
    registry: Any | None = None,
) -> list[dict[str, Any]]:
    widgets = [dict(item) for item in BUILTIN_WIDGETS]
    seen = {item["key"] for item in widgets}
    if registry is not None:
        from ..extensions.runtime import package_is_active

        for entry in registry.list_contributions("widgets"):
            package_key = str(entry.get("package_key") or "")
            if not package_key or not package_is_active(connection, package_key):
                continue
            value = entry.get("value")
            if not isinstance(value, dict):
                continue
            metadata = _metadata(value, source=package_key)
            if metadata is None or metadata["key"] in seen:
                continue
            seen.add(metadata["key"])
            widgets.append(metadata)
    return widgets


def validate_widgets(
    widgets: Any,
    available: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_key = {item["key"]: item for item in available}
    if not isinstance(widgets, list):
        raise ApiError("validation_error", "Widgets must be a list", 422, {"field": "widgets"})
    seen: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for entry in widgets:
        if not isinstance(entry, dict):
            raise ApiError(
                "validation_error", "Each widget must be an object", 422, {"field": "widgets"}
            )
        key = str(entry.get("key") or "")
        if key not in by_key:
            raise ApiError("validation_error", f"Unknown widget: {key}", 422, {"field": "key"})
        if key in seen:
            raise ApiError("validation_error", f"Duplicate widget: {key}", 422, {"field": "key"})
        seen.add(key)
        span = entry.get("span", by_key[key]["default_span"])
        if isinstance(span, bool) or not isinstance(span, int) or span not in SPANS:
            raise ApiError(
                "validation_error",
                "Widget width must be 4, 6, or 12",
                422,
                {"field": "span"},
            )
        enabled = entry.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ApiError(
                "validation_error",
                "Widget enabled must be a boolean",
                422,
                {"field": "enabled"},
            )
        normalized.append({"key": key, "enabled": enabled, "span": span})
    return normalized


def _merge(
    saved: list[dict[str, Any]],
    available: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_key = {item["key"]: item for item in available}
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in saved:
        widget = by_key.get(entry["key"])
        if widget is None or entry["key"] in seen:
            continue
        seen.add(entry["key"])
        result.append({**widget, "enabled": entry["enabled"], "span": entry["span"]})
    for widget in available:
        if widget["key"] in seen:
            continue
        result.append({**widget, "enabled": False, "span": widget["default_span"]})
    return result


def default_layout(available: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**widget, "enabled": True, "span": widget["default_span"]} for widget in available]


def get_stored_layout(
    connection: sqlite3.Connection,
    user_id: str,
    available: list[dict[str, Any]],
    *,
    scope: str = "hub",
) -> list[dict[str, Any]] | None:
    row = connection.execute(
        "SELECT widgets FROM dashboard_layouts WHERE user_id = ? AND scope = ?",
        (user_id, scope),
    ).fetchone()
    if row is None:
        return None
    try:
        saved = validate_widgets(json.loads(row["widgets"]), available)
    except (TypeError, ValueError, ApiError):
        return None
    return _merge(saved, available)


def effective_layout(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    registry: Any | None = None,
    scope: str = "hub",
) -> list[dict[str, Any]]:
    available = available_widgets(connection, registry=registry)
    stored = get_stored_layout(connection, user_id, available, scope=scope)
    return stored if stored is not None else default_layout(available)


def save_layout(
    connection: sqlite3.Connection,
    user_id: str,
    widgets: Any,
    *,
    registry: Any | None = None,
    scope: str = "hub",
) -> list[dict[str, Any]]:
    available = available_widgets(connection, registry=registry)
    normalized = validate_widgets(widgets, available)
    effective = _merge(normalized, available)
    connection.execute(
        """
        INSERT INTO dashboard_layouts (user_id, scope, widgets, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(user_id, scope) DO UPDATE SET
            widgets = excluded.widgets,
            updated_at = excluded.updated_at
        """,
        (
            user_id,
            scope,
            json.dumps(
                [
                    {"key": item["key"], "enabled": item["enabled"], "span": item["span"]}
                    for item in effective
                ]
            ),
            now_iso(),
        ),
    )
    return effective


def reset_layout(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    registry: Any | None = None,
    scope: str = "hub",
) -> list[dict[str, Any]]:
    connection.execute(
        "DELETE FROM dashboard_layouts WHERE user_id = ? AND scope = ?",
        (user_id, scope),
    )
    return effective_layout(connection, user_id, registry=registry, scope=scope)


def has_custom_layout(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    scope: str = "hub",
) -> bool:
    row = connection.execute(
        "SELECT 1 FROM dashboard_layouts WHERE user_id = ? AND scope = ?",
        (user_id, scope),
    ).fetchone()
    return row is not None


def pending_access_requests(
    connection: sqlite3.Connection,
    user_id: str,
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT app_access_requests.id, app_access_requests.app_id,
               app_access_requests.user_id, app_access_requests.message,
               app_access_requests.created_at,
               apps.name AS app_name, apps.slug AS app_slug,
               users.display_name, users.email
        FROM app_access_requests
        JOIN apps ON apps.id = app_access_requests.app_id
        JOIN users ON users.id = app_access_requests.user_id
        JOIN memberships ON memberships.app_id = apps.id
            AND memberships.user_id = ?
        WHERE apps.disabled_at IS NULL
          AND app_access_requests.status = 'pending'
          AND memberships.role IN ('owner', 'admin')
        ORDER BY app_access_requests.created_at ASC, app_access_requests.id ASC
        """,
        (user_id,),
    ).fetchall()
    return [
        {
            "id": row["id"],
            "app_id": row["app_id"],
            "app_name": row["app_name"],
            "app_slug": row["app_slug"],
            "user_id": row["user_id"],
            "display_name": row["display_name"],
            "email": row["email"],
            "message": row["message"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def notification_app_groups(
    connection: sqlite3.Connection,
    user_id: str,
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT COALESCE(apps.slug, '') AS app_slug,
               COALESCE(apps.name, '') AS app_name,
               COUNT(*) AS total,
               SUM(CASE WHEN notifications.read_at IS NULL THEN 1 ELSE 0 END) AS unread
        FROM notifications
        LEFT JOIN apps ON apps.id = notifications.app_id
        WHERE notifications.user_id = ?
        GROUP BY notifications.app_id, apps.slug, apps.name
        ORDER BY unread DESC, total DESC, app_name ASC
        """,
        (user_id,),
    ).fetchall()
    return [
        {
            "app_slug": str(row["app_slug"]),
            "app_name": str(row["app_name"]),
            "total": int(row["total"] or 0),
            "unread": int(row["unread"] or 0),
        }
        for row in rows
    ]


def open_comment_threads(
    connection: sqlite3.Connection,
    user_id: str,
    *,
    registry: Any | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT comments.id, comments.app_id, comments.target_type, comments.target_id,
               comments.body, comments.created_at,
               apps.name AS app_name, apps.slug AS app_slug,
               users.display_name AS author_name
        FROM comments
        JOIN apps ON apps.id = comments.app_id
        JOIN memberships ON memberships.app_id = comments.app_id
            AND memberships.user_id = ?
        JOIN users ON users.id = comments.author_id
        WHERE comments.parent_id IS NULL
          AND comments.status = 'open'
          AND comments.deleted_at IS NULL
          AND apps.disabled_at IS NULL
        ORDER BY comments.created_at DESC, comments.rowid DESC
        LIMIT ?
        """,
        (user_id, max(1, min(int(limit), 20))),
    ).fetchall()
    threads = []
    for row in rows:
        app_id = str(row["app_id"])
        target_type = str(row["target_type"])
        target_id = str(row["target_id"])
        title = target_type
        url = ""
        if registry is not None:
            record = registry.get_active_contribution("comment_targets", target_type)
            handler = record.get("value") if record else None
            if isinstance(handler, dict):
                try:
                    title = str(handler["title"](connection, app_id, target_id) or title)
                    url = str(handler["url"](connection, app_id, target_id) or "")
                except Exception:  # noqa: BLE001 - widget falls back to target metadata
                    title = target_type
                    url = ""
        body = str(row["body"] or "")
        if len(body) > 120:
            body = body[:117] + "..."
        threads.append(
            {
                "id": str(row["id"]),
                "app_name": str(row["app_name"]),
                "app_slug": str(row["app_slug"]),
                "author": str(row["author_name"]),
                "body": body,
                "created_at": str(row["created_at"]),
                "title": title,
                "url": url or f"/a/{row['app_slug']}",
            }
        )
    return threads


def widget_content(
    connection: sqlite3.Connection,
    user: dict[str, Any],
    widget_key: str,
    *,
    registry: Any | None = None,
) -> dict[str, Any]:
    if widget_key == "continue":
        return {"kind": "apps", "apps": list_apps_for_user(connection, user["id"])}
    if widget_key == "access_requests":
        return {"kind": "access_requests", "requests": pending_access_requests(connection, user["id"])}
    if widget_key == "notifications":
        return {
            "kind": "notifications",
            "groups": notification_app_groups(connection, user["id"]),
        }
    if widget_key == "comments":
        return {
            "kind": "comments",
            "threads": open_comment_threads(connection, user["id"], registry=registry),
        }
    if widget_key == "account":
        return {"kind": "account", "user": user}
    if registry is not None:
        from ..extensions.runtime import package_is_active

        for entry in registry.list_contributions("widgets"):
            package_key = str(entry.get("package_key") or "")
            if not package_key or not package_is_active(connection, package_key):
                continue
            value = entry.get("value")
            if isinstance(value, dict) and str(value.get("key") or "") == widget_key:
                renderer: Callable | None = value.get("render")
                rendered = renderer({"user": user}) if callable(renderer) else ""
                return {"kind": "extension", "html": rendered}
    raise ApiError("not_found", "Widget not found", 404)
