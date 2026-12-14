from __future__ import annotations

from flask import Blueprint, Response, g, request

from ..auth import app_required, client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.comments import (
    attach_file,
    create_comment,
    delete_comment,
    detach_file,
    edit_comment,
    list_comments,
    resolve_comment,
)
from ..errors import ApiError
from .responses import success

comments_api = Blueprint("comments_api", __name__)


def _moderator() -> bool:
    return str(g.get("role") or "") in {"owner", "admin"}


def _check_comment(app_id: str, comment_id: str) -> None:
    row = get_db().execute(
        "SELECT app_id FROM comments WHERE id = ? AND deleted_at IS NULL", (comment_id,)
    ).fetchone()
    if row is None or row["app_id"] != app_id:
        raise ApiError("not_found", "Comment not found", 404)


@comments_api.get("/api/v1/apps/<app_id>/comments")
@app_required("content.read")
def index(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    target_type = str(request.args.get("target_type") or "").strip()
    target_id = str(request.args.get("target_id") or "").strip()
    if not target_type or not target_id:
        raise ApiError(
            "validation_error",
            "target_type and target_id are required",
            422,
            {"field": "target_id"},
        )
    comments = list_comments(
        get_db(), app_id, target_type, target_id, actor_id=user["id"]
    )
    return success({"comments": comments})


@comments_api.post("/api/v1/apps/<app_id>/comments")
@app_required("comments.write")
def create(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Comment body must be an object", 422)
    connection = get_db()
    with transaction(connection):
        comment = create_comment(
            connection,
            app_id,
            user["id"],
            payload.get("target_type"),
            payload.get("target_id"),
            payload.get("body"),
            anchor=payload.get("anchor"),
            parent_id=payload.get("parent_id"),
            attachment_ids=payload.get("attachment_ids"),
        )
        write_audit(
            connection,
            user["id"],
            "comment.created",
            "comment",
            comment["id"],
            app_id=app_id,
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"comment": comment}, 201)


@comments_api.patch("/api/v1/apps/<app_id>/comments/<comment_id>")
@app_required("comments.write")
def edit(app_id: str, comment_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    _check_comment(app_id, comment_id)
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    with transaction(connection):
        comment = edit_comment(
            connection,
            comment_id,
            user["id"],
            payload.get("body"),
            moderate=_moderator(),
        )
        write_audit(
            connection,
            user["id"],
            "comment.updated",
            "comment",
            comment_id,
            app_id=app_id,
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"comment": comment})


@comments_api.post("/api/v1/apps/<app_id>/comments/<comment_id>/resolve")
@app_required("comments.write")
def resolve(app_id: str, comment_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    _check_comment(app_id, comment_id)
    payload = request.get_json(silent=True) or {}
    resolved = payload.get("resolved", True)
    if not isinstance(resolved, bool):
        raise ApiError("validation_error", "resolved must be a boolean", 422, {"field": "resolved"})
    connection = get_db()
    with transaction(connection):
        comment = resolve_comment(connection, comment_id, resolved)
        write_audit(
            connection,
            user["id"],
            "comment.resolved" if resolved else "comment.reopened",
            "comment",
            comment_id,
            app_id=app_id,
            details={"resolved": resolved},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"comment": comment})


@comments_api.delete("/api/v1/apps/<app_id>/comments/<comment_id>")
@app_required("comments.write")
def delete(app_id: str, comment_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    _check_comment(app_id, comment_id)
    connection = get_db()
    with transaction(connection):
        delete_comment(connection, comment_id, user["id"], moderate=_moderator())
        write_audit(
            connection,
            user["id"],
            "comment.deleted",
            "comment",
            comment_id,
            app_id=app_id,
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"ok": True})


@comments_api.post("/api/v1/apps/<app_id>/comments/<comment_id>/attachments")
@app_required("comments.write")
def attach(app_id: str, comment_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    with transaction(connection):
        comment = attach_file(
            connection,
            app_id,
            comment_id,
            str(payload.get("file_id") or ""),
            user["id"],
            moderate=_moderator(),
        )
        write_audit(
            connection,
            user["id"],
            "comment.attachment_added",
            "comment",
            comment_id,
            app_id=app_id,
            details={"file_id": payload.get("file_id")},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"comment": comment}, 201)


@comments_api.delete("/api/v1/apps/<app_id>/comments/<comment_id>/attachments/<file_id>")
@app_required("comments.write")
def detach(app_id: str, comment_id: str, file_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        comment = detach_file(
            connection,
            app_id,
            comment_id,
            file_id,
            user["id"],
            moderate=_moderator(),
        )
        write_audit(
            connection,
            user["id"],
            "comment.attachment_removed",
            "comment",
            comment_id,
            app_id=app_id,
            details={"file_id": file_id},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"comment": comment})
