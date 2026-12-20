from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from polyglav_hub.domain.apps import get_membership
from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.domain.revisions import list_revisions, record_revision
from polyglav_hub.errors import ApiError

from .links import sync_page_links
from .services import page_dict, require_page

REVISION_TARGET = "pages.page"
REVISION_WINDOW_SECONDS = 60


def _page_exists(connection: sqlite3.Connection, app_id: str, page_id: str) -> bool:
    return (
        connection.execute(
            "SELECT 1 FROM pages WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
            (page_id, app_id),
        ).fetchone()
        is not None
    )


def _page_access(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    user_id: str,
) -> bool:
    return get_membership(connection, app_id, user_id) is not None


def _page_blocks(
    connection: sqlite3.Connection, app_id: str, page_id: str
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT * FROM blocks
        WHERE app_id = ? AND container_type = 'pages.page' AND container_id = ?
          AND deleted_at IS NULL
        ORDER BY position ASC, rowid ASC
        """,
        (app_id, page_id),
    ).fetchall()
    result = []
    for row in rows:
        try:
            properties = json.loads(row["properties_json"])
        except (TypeError, ValueError):
            properties = {}
        result.append(
            {
                "id": row["id"],
                "type": row["type"],
                "text": row["text"],
                "properties": properties,
                "position": int(row["position"]),
                "created_by": row["created_by"],
            }
        )
    return result


def page_snapshot(
    connection: sqlite3.Connection, app_id: str, page_id: str
) -> dict[str, Any]:
    page = page_dict(require_page(connection, app_id, page_id)) or {}
    link_rows = connection.execute(
        """
        SELECT target_page_id, source_block_id FROM page_links
        WHERE app_id = ? AND source_page_id = ?
        ORDER BY created_at ASC, id ASC
        """,
        (app_id, page_id),
    ).fetchall()
    return {
        "page": page,
        "blocks": _page_blocks(connection, app_id, page_id),
        "links": [
            {"page_id": row["target_page_id"], "block_id": row["source_block_id"]}
            for row in link_rows
        ],
    }


def _within_window(created_at: str) -> bool:
    try:
        created = datetime.fromisoformat(created_at)
    except ValueError:
        return False
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - created).total_seconds() <= REVISION_WINDOW_SECONDS


def snapshot_page(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    actor_id: str,
    reason: str = "autosave",
    *,
    coalesce: bool = True,
    kind: str = "minor",
    label: str = "",
) -> dict[str, Any]:
    data = page_snapshot(connection, app_id, page_id)
    if coalesce and kind == "minor":
        latest = connection.execute(
            """
            SELECT * FROM revisions
            WHERE app_id = ? AND target_type = ? AND target_id = ?
            ORDER BY revision_number DESC LIMIT 1
            """,
            (app_id, REVISION_TARGET, page_id),
        ).fetchone()
        if (
            latest is not None
            and latest["kind"] == "minor"
            and latest["actor_id"] == actor_id
            and latest["reason"] == str(reason or "")[:500]
            and _within_window(str(latest["created_at"]))
        ):
            connection.execute(
                "UPDATE revisions SET data_json = ? WHERE id = ?",
                (json.dumps(data, sort_keys=True), latest["id"]),
            )
            from polyglav_hub.domain.revisions import get_revision

            return get_revision(connection, str(latest["id"])) or {}
    return record_revision(
        connection, app_id, REVISION_TARGET, page_id, data, actor_id, reason,
        kind=kind, label=label,
    )


def _restore_blocks(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    actor_id: str | None,
    blocks: list[dict[str, Any]],
) -> None:
    now = now_iso()
    connection.execute(
        """
        UPDATE blocks SET deleted_at = ?, deleted_by = ?, updated_at = ?
        WHERE app_id = ? AND container_type = 'pages.page' AND container_id = ?
          AND deleted_at IS NULL
        """,
        (now, actor_id, now, app_id, page_id),
    )
    for index, item in enumerate(blocks, start=1):
        block_type = str(item.get("type") or "paragraph")
        properties = item.get("properties")
        if not isinstance(properties, dict):
            properties = {}
        connection.execute(
            """
            INSERT INTO blocks
                (id, app_id, container_type, container_id, type, text,
                 properties_json, position, created_by, created_at, updated_at)
            VALUES (?, ?, 'pages.page', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id(),
                app_id,
                page_id,
                block_type,
                str(item.get("text") or ""),
                json.dumps(properties, sort_keys=True),
                int(item.get("position") or index),
                str(item.get("created_by") or actor_id or ""),
                now,
                now,
            ),
        )


def restore_page_revision(
    connection: sqlite3.Connection, revision: dict[str, Any]
) -> dict[str, Any]:
    app_id = str(revision["app_id"])
    page_id = str(revision["target_id"])
    actor_id = str(revision.get("actor_id") or "") or None
    data = revision.get("data") or {}
    page_data = data.get("page") if isinstance(data, dict) else None
    if not isinstance(page_data, dict):
        raise ApiError("validation_error", "Revision snapshot is invalid", 422)
    require_page(connection, app_id, page_id)
    snapshot_page(
        connection,
        app_id,
        page_id,
        actor_id or str(page_data.get("created_by") or ""),
        "before restore",
        coalesce=False,
    )
    parent_id = page_data.get("parent_id")
    if parent_id and (
        parent_id == page_id
        or connection.execute(
            "SELECT 1 FROM pages WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
            (parent_id, app_id),
        ).fetchone()
        is None
    ):
        parent_id = None
    now = now_iso()
    connection.execute(
        """
        UPDATE pages SET title = ?, icon = ?, kind = ?, metadata_json = ?,
                         parent_id = ?, updated_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (
            str(page_data.get("title") or "Restored page"),
            str(page_data.get("icon") or "note"),
            str(page_data.get("kind") or "document"),
            json.dumps(page_data.get("metadata") or {}, sort_keys=True),
            parent_id,
            now,
            page_id,
            app_id,
        ),
    )
    blocks = data.get("blocks") or []
    if isinstance(blocks, list):
        _restore_blocks(connection, app_id, page_id, actor_id, blocks)
    sync_page_links(connection, app_id, page_id)
    from .indexing import index_page

    index_page(connection, app_id, page_id)
    return {
        "page": page_dict(require_page(connection, app_id, page_id)) or {},
        "blocks": _page_blocks(connection, app_id, page_id),
    }


def page_revision_changes(
    current: dict[str, Any], previous: dict[str, Any] | None
) -> list[str]:
    if previous is None:
        return ["Initial version"]
    current_data = current.get("data") or {}
    previous_data = previous.get("data") or {}
    current_page = current_data.get("page") or {}
    previous_page = previous_data.get("page") or {}
    changes: list[str] = []
    for key, label in (("title", "Title"), ("icon", "Icon"), ("parent_id", "Parent"), ("kind", "Kind")):
        if current_page.get(key) != previous_page.get(key):
            changes.append(f"{label}: {previous_page.get(key) or 'none'} → {current_page.get(key) or 'none'}")
    if (current_page.get("metadata") or {}) != (previous_page.get("metadata") or {}):
        changes.append("Metadata changed")
    current_blocks = {str(block.get("id")): block for block in current_data.get("blocks") or [] if isinstance(block, dict)}
    previous_blocks = {str(block.get("id")): block for block in previous_data.get("blocks") or [] if isinstance(block, dict)}
    current_order = [str(item) for item in current_blocks]
    previous_order = [str(item) for item in previous_blocks]

    def label_for(block: dict[str, Any]) -> str:
        text = str(block.get("text") or "").strip().replace("\n", " ")
        if text:
            return f"“{text[:60]}”"
        return str(block.get("type") or "block")

    for block_id in previous_order:
        if block_id not in current_blocks:
            changes.append(f"Removed block {label_for(previous_blocks[block_id])}")
    for block_id in current_order:
        if block_id not in previous_blocks:
            changes.append(f"Added block {label_for(current_blocks[block_id])}")
    for block_id in current_order:
        if block_id not in previous_blocks:
            continue
        current_block = current_blocks[block_id]
        previous_block = previous_blocks[block_id]
        if current_block.get("type") != previous_block.get("type"):
            changes.append(f"Changed block type {previous_block.get('type')} → {current_block.get('type')}")
        elif current_block.get("text") != previous_block.get("text"):
            changes.append(f"Changed block {label_for(current_block)}")
        elif (current_block.get("properties") or {}) != (previous_block.get("properties") or {}):
            changes.append(f"Updated block properties for {label_for(current_block)}")
    if [item for item in previous_order if item in current_blocks] != [item for item in current_order if item in previous_blocks]:
        changes.append("Reordered blocks")
    if current_data.get("links") != previous_data.get("links"):
        changes.append("Page links changed")
    return changes or ["No changes"]


def page_revision_handler() -> dict[str, Any]:
    return {
        "key": REVISION_TARGET,
        "exists": _page_exists,
        "can_access": _page_access,
        "restore": restore_page_revision,
    }


def history(
    connection: sqlite3.Connection,
    app_id: str,
    page_id: str,
    *,
    limit: int = 50,
    offset: int = 0,
) -> list[dict[str, Any]]:
    require_page(connection, app_id, page_id)
    return list_revisions(
        connection, app_id, REVISION_TARGET, page_id, limit=limit, offset=offset
    )
