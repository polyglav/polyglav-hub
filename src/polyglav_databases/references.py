from __future__ import annotations

import sqlite3
from typing import Any

from polyglav_hub.domain.apps import list_apps_for_user
from polyglav_hub.domain.permissions import app_access
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.dependencies import app_declares_module
from polyglav_pages import services as pages

UNAVAILABLE = {"unavailable": True}


def _unavailable() -> dict[str, Any]:
    return dict(UNAVAILABLE)


def resolve_page_reference(
    connection: sqlite3.Connection,
    actor_id: str,
    target_app_id: str,
    target_page_id: str,
) -> dict[str, Any]:
    if not target_app_id or not target_page_id or not actor_id:
        return _unavailable()
    try:
        target_app, _membership = app_access(connection, target_app_id, actor_id, "app.read")
        if not app_declares_module(connection, target_app_id, "pages"):
            return _unavailable()
        page = pages.get_page(connection, target_app_id, target_page_id)
        if page is None:
            return _unavailable()
        return {
            "app_id": target_app_id,
            "page_id": target_page_id,
            "title": str(page["title"]),
            "url": f"/a/{target_app['slug']}/pages/{target_page_id}",
            "unavailable": False,
        }
    except ApiError:
        return _unavailable()
    except Exception:  # noqa: BLE001 - inaccessible target is unavailable
        return _unavailable()


def validate_page_reference(
    connection: sqlite3.Connection,
    actor_id: str,
    ref: Any,
) -> dict[str, str]:
    if not isinstance(ref, dict):
        raise ApiError(
            "validation_error",
            "Page reference must be an object",
            422,
            {"field": "page_reference"},
        )
    target_app_id = str(ref.get("app_id") or ref.get("target_app_id") or "").strip()
    target_page_id = str(ref.get("page_id") or ref.get("target_page_id") or "").strip()
    if not target_app_id or not target_page_id:
        raise ApiError(
            "validation_error",
            "Page reference requires an accessible page",
            422,
            {"field": "page_reference"},
        )
    resolved = resolve_page_reference(
        connection, actor_id, target_app_id, target_page_id
    )
    if resolved.get("unavailable"):
        raise ApiError(
            "validation_error",
            "Page reference is unavailable",
            422,
            {"field": "page_reference"},
        )
    return {"app_id": target_app_id, "page_id": target_page_id}


def list_accessible_pages(
    connection: sqlite3.Connection,
    actor_id: str,
    *,
    query: str = "",
    limit: int = 50,
) -> list[dict[str, Any]]:
    needle = str(query or "").strip().lower()
    results: list[dict[str, Any]] = []
    for app_data in list_apps_for_user(connection, actor_id):
        if len(results) >= limit:
            break
        app_id = str(app_data["id"])
        if not app_declares_module(connection, app_id, "pages"):
            continue
        try:
            app_pages = pages.list_pages(connection, app_id)
        except ApiError:
            continue
        for page in app_pages:
            title = str(page["title"])
            if needle and needle not in title.lower():
                continue
            results.append(
                {
                    "app_id": app_id,
                    "app_name": str(app_data["name"]),
                    "app_slug": str(app_data["slug"]),
                    "page_id": str(page["id"]),
                    "title": title,
                    "url": f"/a/{app_data['slug']}/pages/{page['id']}",
                }
            )
            if len(results) >= limit:
                break
    return results
