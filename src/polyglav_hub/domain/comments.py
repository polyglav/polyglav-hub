from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from flask import current_app, has_app_context

from ..errors import ApiError
from .apps import get_membership, require_app
from .clock import new_id, now_iso
from .files import get_public_file, public_file_dict
from .users import get_user_by_email

_MENTION_RE = re.compile(r"@([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")


def _target_handler(target_type: str, *, error_status: int = 422) -> dict[str, Any]:
    if not target_type:
        raise ApiError("validation_error", "Comment target type is required", 422, {"field": "target_type"})
    if not has_app_context():
        raise ApiError("validation_error", "Comment target handler is unavailable", 422, {"field": "target_type"})
    registry = current_app.extensions.get("extensions")
    record = registry.get_active_contribution("comment_targets", target_type) if registry else None
    if record is None:
        raise ApiError("validation_error", "Unknown comment target", error_status, {"field": "target_type"})
    handler = record["value"]
    if not isinstance(handler, dict):
        raise ApiError("validation_error", "Invalid comment target handler", 422, {"field": "target_type"})
    for hook in ("exists", "can_access", "validate_anchor", "title", "url"):
        if not callable(handler.get(hook)):
            raise ApiError("validation_error", f"Comment target handler is missing {hook}", 422, {"field": "target_type"})
    return handler


def _validate_target(
    connection: sqlite3.Connection,
    app_id: str,
    target_type: str,
    target_id: str,
    actor_id: str,
    anchor: Any,
) -> tuple[dict[str, Any], Any]:
    handler = _target_handler(target_type)
    if not str(target_id or "").strip():
        raise ApiError("validation_error", "Comment target id is required", 422, {"field": "target_id"})
    clean_target = str(target_id).strip()
    if not handler["exists"](connection, app_id, clean_target):
        raise ApiError("not_found", "Comment target not found", 404)
    if not handler["can_access"](connection, app_id, clean_target, actor_id):
        raise ApiError("forbidden", "You cannot access this comment target", 403)
    raw_anchor = anchor if anchor is not None else {}
    if not isinstance(raw_anchor, dict):
        raise ApiError("validation_error", "Anchor must be an object", 422, {"field": "anchor"})
    try:
        clean_anchor = handler["validate_anchor"](connection, app_id, clean_target, raw_anchor)
    except ApiError:
        raise
    except Exception as error:  # noqa: BLE001 - target validation failures are user errors
        raise ApiError("validation_error", f"Invalid anchor: {error}", 422, {"field": "anchor"}) from None
    if not isinstance(clean_anchor, dict):
        raise ApiError("validation_error", "Anchor validation must return an object", 422, {"field": "anchor"})
    try:
        json.dumps(clean_anchor)
    except (TypeError, ValueError):
        raise ApiError("validation_error", "Anchor must be JSON", 422, {"field": "anchor"}) from None
    return handler, clean_anchor


def _body(value: Any) -> str:
    body = str(value or "").strip()
    if not body or len(body) > 4000:
        raise ApiError("validation_error", "Comment body must be 1 to 4000 characters", 422, {"field": "body"})
    return body


def _attachments_for(connection: sqlite3.Connection, comment_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT files.*
        FROM comment_attachments
        JOIN files ON files.id = comment_attachments.file_id
        WHERE comment_attachments.comment_id = ? AND files.deleted_at IS NULL
        ORDER BY comment_attachments.created_at ASC, files.filename ASC
        """,
        (comment_id,),
    ).fetchall()
    return [public_file_dict(row) or {} for row in rows]


def comment_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    try:
        anchor = json.loads(row["anchor_json"])
    except (TypeError, ValueError):
        anchor = {}
    data = {
        "id": row["id"],
        "app_id": row["app_id"],
        "target_type": row["target_type"],
        "target_id": row["target_id"],
        "anchor": anchor,
        "parent_id": row["parent_id"],
        "author_id": row["author_id"],
        "body": row["body"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    keys = row.keys()
    if "author_display_name" in keys:
        data["author"] = {
            "id": row["author_id"],
            "display_name": row["author_display_name"],
            "email": row["author_email"],
        }
    if "attachment_list" in keys:
        data["attachments"] = row["attachment_list"]
    return data


def _comment_row(connection: sqlite3.Connection, comment_id: str) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT comments.*, users.display_name AS author_display_name,
               users.email AS author_email
        FROM comments JOIN users ON users.id = comments.author_id
        WHERE comments.id = ? AND comments.deleted_at IS NULL
        """,
        (comment_id,),
    ).fetchone()


def _with_attachments(connection: sqlite3.Connection, row: sqlite3.Row | None) -> dict[str, Any]:
    data = comment_dict(row) or {}
    data["attachments"] = _attachments_for(connection, str(data.get("id") or ""))
    return data


def get_comment(connection: sqlite3.Connection, comment_id: str) -> dict[str, Any] | None:
    row = _comment_row(connection, comment_id)
    return _with_attachments(connection, row) if row is not None else None


def _notify(
    connection: sqlite3.Connection,
    user_id: str,
    notification_type: str,
    title: str,
    *,
    app_id: str,
    actor_id: str,
    body: str,
    url: str,
    entity_type: str,
    entity_id: str,
) -> None:
    if user_id == actor_id:
        return
    try:
        from .notifications import create_notification
    except ImportError:
        create_notification = None
    if create_notification is not None:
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
            entity_id=entity_id,
        )
        return
    connection.execute(
        """
        INSERT INTO notifications
            (id, app_id, user_id, type, title, body, url, actor_id,
             entity_type, entity_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            new_id(),
            app_id,
            user_id,
            notification_type,
            title,
            body,
            url,
            actor_id,
            entity_type,
            entity_id,
            now_iso(),
        ),
    )


def _validate_attachments(
    connection: sqlite3.Connection,
    app_id: str,
    attachment_ids: Any,
) -> list[str]:
    if attachment_ids is None:
        return []
    if not isinstance(attachment_ids, list):
        raise ApiError("validation_error", "attachments must be a list", 422, {"field": "attachments"})
    result: list[str] = []
    seen: set[str] = set()
    for raw in attachment_ids:
        file_id = str(raw or "").strip()
        if not file_id or file_id in seen:
            continue
        file = get_public_file(connection, file_id)
        if file is None or file["app_id"] != app_id:
            raise ApiError("not_found", "Attachment file not found", 404)
        seen.add(file_id)
        result.append(file_id)
    return result


def _attach(
    connection: sqlite3.Connection,
    comment_id: str,
    file_ids: list[str],
    actor_id: str,
) -> None:
    now = now_iso()
    for file_id in file_ids:
        connection.execute(
            """
            INSERT OR IGNORE INTO comment_attachments
                (comment_id, file_id, attached_by, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (comment_id, file_id, actor_id, now),
        )


def _notify_mentions_and_reply(
    connection: sqlite3.Connection,
    *,
    comment_id: str,
    app_id: str,
    author_id: str,
    body: str,
    target_url: str,
    parent_id: str | None,
) -> None:
    notified: set[str] = set()
    if parent_id:
        parent = _comment_row(connection, parent_id)
        if parent is not None and parent["author_id"] != author_id:
            notified.add(str(parent["author_id"]))
            _notify(
                connection,
                str(parent["author_id"]),
                "comment.reply",
                "New reply to your comment",
                app_id=app_id,
                actor_id=author_id,
                body=body[:200],
                url=target_url,
                entity_type="comment",
                entity_id=comment_id,
            )
    for email in sorted(set(_MENTION_RE.findall(body))):
        user = get_user_by_email(connection, email)
        if user is None or user["id"] == author_id:
            continue
        if get_membership(connection, app_id, user["id"]) is None:
            continue
        connection.execute(
            "INSERT OR IGNORE INTO comment_mentions (comment_id, user_id) VALUES (?, ?)",
            (comment_id, user["id"]),
        )
        if user["id"] in notified:
            continue
        notified.add(str(user["id"]))
        _notify(
            connection,
            str(user["id"]),
            "comment.mention",
            "You were mentioned in a comment",
            app_id=app_id,
            actor_id=author_id,
            body=body[:200],
            url=target_url,
            entity_type="comment",
            entity_id=comment_id,
        )


def create_comment(
    connection: sqlite3.Connection,
    app_id: str,
    author_id: str,
    target_type: Any,
    target_id: Any,
    body: Any,
    *,
    actor_id: str | None = None,
    anchor: Any = None,
    parent_id: str | None = None,
    attachment_ids: Any = None,
) -> dict[str, Any]:
    require_app(connection, app_id)
    actor = actor_id or author_id
    clean_type = str(target_type or "").strip()
    clean_target = str(target_id or "").strip()
    handler, clean_anchor = _validate_target(
        connection,
        app_id,
        clean_type,
        clean_target,
        actor,
        anchor,
    )
    clean_body = _body(body)
    files = _validate_attachments(connection, app_id, attachment_ids)
    if parent_id:
        parent = _comment_row(connection, parent_id)
        if (
            parent is None
            or parent["app_id"] != app_id
            or parent["target_type"] != clean_type
            or parent["target_id"] != clean_target
        ):
            raise ApiError("not_found", "Parent comment not found", 404)
    comment_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO comments
            (id, app_id, target_type, target_id, anchor_json, parent_id,
             author_id, body, status, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
        """,
        (
            comment_id,
            app_id,
            clean_type,
            clean_target,
            json.dumps(clean_anchor, sort_keys=True),
            parent_id,
            actor,
            clean_body,
            now,
            now,
        ),
    )
    _attach(connection, comment_id, files, actor)
    try:
        target_url = str(handler["url"](connection, app_id, clean_target) or "")
    except Exception:  # noqa: BLE001 - target metadata failure must not lose comment
        target_url = ""
    _notify_mentions_and_reply(
        connection,
        comment_id=comment_id,
        app_id=app_id,
        author_id=actor,
        body=clean_body,
        target_url=target_url,
        parent_id=parent_id,
    )
    return _with_attachments(connection, _comment_row(connection, comment_id))


def list_comments(
    connection: sqlite3.Connection,
    app_id: str,
    target_type: str,
    target_id: str,
    *,
    actor_id: str,
) -> list[dict[str, Any]]:
    _validate_target(connection, app_id, target_type, target_id, actor_id, {})
    rows = connection.execute(
        """
        SELECT comments.*, users.display_name AS author_display_name,
               users.email AS author_email
        FROM comments JOIN users ON users.id = comments.author_id
        WHERE comments.app_id = ? AND comments.target_type = ?
          AND comments.target_id = ? AND comments.deleted_at IS NULL
        ORDER BY comments.created_at ASC, comments.rowid ASC
        """,
        (app_id, str(target_type), str(target_id)),
    ).fetchall()
    return [_with_attachments(connection, row) for row in rows]


def edit_comment(
    connection: sqlite3.Connection,
    comment_id: str,
    actor_id: str,
    body: Any,
    *,
    moderate: bool = False,
) -> dict[str, Any]:
    row = _comment_row(connection, comment_id)
    if row is None:
        raise ApiError("not_found", "Comment not found", 404)
    if row["author_id"] != actor_id and not moderate:
        raise ApiError("forbidden", "Only the author can edit this comment", 403)
    connection.execute(
        "UPDATE comments SET body = ?, updated_at = ? WHERE id = ?",
        (_body(body), now_iso(), comment_id),
    )
    return _with_attachments(connection, _comment_row(connection, comment_id))


def resolve_comment(
    connection: sqlite3.Connection,
    comment_id: str,
    resolved: bool = True,
) -> dict[str, Any]:
    row = _comment_row(connection, comment_id)
    if row is None:
        raise ApiError("not_found", "Comment not found", 404)
    status = "resolved" if resolved else "open"
    connection.execute(
        "UPDATE comments SET status = ?, updated_at = ? WHERE id = ?",
        (status, now_iso(), comment_id),
    )
    return _with_attachments(connection, _comment_row(connection, comment_id))


def delete_comment(
    connection: sqlite3.Connection,
    comment_id: str,
    actor_id: str,
    *,
    moderate: bool = False,
) -> None:
    row = _comment_row(connection, comment_id)
    if row is None:
        raise ApiError("not_found", "Comment not found", 404)
    if row["author_id"] != actor_id and not moderate:
        raise ApiError("forbidden", "Only the author can delete this comment", 403)
    now = now_iso()
    connection.execute(
        "UPDATE comments SET deleted_at = ?, deleted_by = ?, updated_at = ? WHERE id = ?",
        (now, actor_id, now, comment_id),
    )


def _owned_comment(
    connection: sqlite3.Connection,
    app_id: str,
    comment_id: str,
    actor_id: str,
    moderate: bool,
) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM comments WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
        (comment_id, app_id),
    ).fetchone()
    if row is None:
        raise ApiError("not_found", "Comment not found", 404)
    if row["author_id"] != actor_id and not moderate:
        raise ApiError("forbidden", "Only the author can change attachments", 403)
    return row


def attach_file(
    connection: sqlite3.Connection,
    app_id: str,
    comment_id: str,
    file_id: str,
    actor_id: str,
    *,
    moderate: bool = False,
) -> dict[str, Any]:
    _owned_comment(connection, app_id, comment_id, actor_id, moderate)
    file = get_public_file(connection, str(file_id or "").strip())
    if file is None or file["app_id"] != app_id:
        raise ApiError("not_found", "Attachment file not found", 404)
    _attach(connection, comment_id, [file["id"]], actor_id)
    return _with_attachments(connection, _comment_row(connection, comment_id))


def detach_file(
    connection: sqlite3.Connection,
    app_id: str,
    comment_id: str,
    file_id: str,
    actor_id: str,
    *,
    moderate: bool = False,
) -> dict[str, Any]:
    _owned_comment(connection, app_id, comment_id, actor_id, moderate)
    connection.execute(
        "DELETE FROM comment_attachments WHERE comment_id = ? AND file_id = ?",
        (comment_id, file_id),
    )
    return _with_attachments(connection, _comment_row(connection, comment_id))
