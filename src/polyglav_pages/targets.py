from __future__ import annotations

import sqlite3
from typing import Any

from polyglav_hub.domain.apps import get_membership
from polyglav_hub.errors import ApiError

from .services import page_dict, require_page


def _app_slug(connection: sqlite3.Connection, app_id: str) -> str:
    row = connection.execute(
        "SELECT slug FROM apps WHERE id = ? AND disabled_at IS NULL", (app_id,)
    ).fetchone()
    if row is None:
        raise ApiError("not_found", "App not found", 404)
    return str(row["slug"])


def _block_row(
    connection: sqlite3.Connection, app_id: str, block_id: str
) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT * FROM blocks
        WHERE id = ? AND app_id = ? AND container_type = 'pages.page'
          AND deleted_at IS NULL
        """,
        (block_id, app_id),
    ).fetchone()


def _page_exists(connection: sqlite3.Connection, app_id: str, page_id: str) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM pages WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
            (page_id, app_id),
        ).fetchone()
        is not None
    )


def _block_exists(connection: sqlite3.Connection, app_id: str, block_id: str) -> bool:
    return _block_row(connection, app_id, block_id) is not None


def _member(connection: sqlite3.Connection, app_id: str, target_id: str, user_id: str) -> bool:
    return get_membership(connection, app_id, user_id) is not None


def _validate_page_anchor(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    anchor: dict[str, Any],
) -> dict[str, Any]:
    allowed = {"block_id"}
    unexpected = sorted(key for key in anchor if key not in allowed)
    if unexpected:
        raise ApiError("validation_error", "Unsupported page anchor", 422, {"fields": unexpected})
    result: dict[str, Any] = {}
    if "block_id" in anchor:
        block_id = str(anchor.get("block_id") or "")
        row = _block_row(connection, app_id, block_id)
        if row is None or row["container_id"] != page_id:
            raise ApiError("validation_error", "Anchor block is not on this page", 422)
        result["block_id"] = block_id
    return result


def _validate_block_anchor(
    connection: sqlite3.Connection,
    app_id: str,
    block_id: str,
    anchor: dict[str, Any],
) -> dict[str, Any]:
    if anchor:
        raise ApiError("validation_error", "Block anchors do not take fields", 422)
    return {}


def page_target_handler() -> dict[str, Any]:
    def title(connection: sqlite3.Connection, app_id: str, target_id: str) -> str:
        return str(require_page(connection, app_id, target_id)["title"])

    def url(connection: sqlite3.Connection, app_id: str, target_id: str) -> str:
        return f"/a/{_app_slug(connection, app_id)}/pages/{target_id}"

    return {
        "key": "pages.page",
        "exists": _page_exists,
        "can_access": _member,
        "validate_anchor": _validate_page_anchor,
        "title": title,
        "url": url,
    }


def block_target_handler() -> dict[str, Any]:
    def title(connection: sqlite3.Connection, app_id: str, target_id: str) -> str:
        row = _block_row(connection, app_id, target_id)
        if row is None:
            raise ApiError("not_found", "Block not found", 404)
        text = str(row["text"] or "").strip()
        if text:
            return text[:120]
        return f"{row['type']} block"

    def url(connection: sqlite3.Connection, app_id: str, target_id: str) -> str:
        row = _block_row(connection, app_id, target_id)
        if row is None:
            raise ApiError("not_found", "Block not found", 404)
        slug = _app_slug(connection, app_id)
        return f"/a/{slug}/pages/{row['container_id']}#block-{target_id}"

    return {
        "key": "pages.block",
        "exists": _block_exists,
        "can_access": _member,
        "validate_anchor": _validate_block_anchor,
        "title": title,
        "url": url,
    }
