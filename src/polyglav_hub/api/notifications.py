from __future__ import annotations

from flask import Blueprint, Response, request

from ..auth import current_user, login_required
from ..db import get_db, transaction
from ..domain.notifications import (
    count_notifications,
    list_notifications,
    mark_all_read,
    mark_read,
    unread_count,
)
from ..errors import ApiError
from .responses import success

notifications_api = Blueprint(
    "notifications_api", __name__, url_prefix="/api/v1/notifications"
)


def _bounded_args() -> tuple[int, int]:
    try:
        limit = int(request.args.get("limit", 50))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        raise ApiError("validation_error", "limit and offset must be integers", 422) from None
    return max(1, min(limit, 200)), max(0, offset)


@notifications_api.get("")
@login_required
def index() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    limit, offset = _bounded_args()
    app_id = str(request.args.get("app_id") or "").strip() or None
    unread_only = request.args.get("unread") in {"1", "true", "yes"}
    items = list_notifications(
        connection,
        user["id"],
        app_id=app_id,
        unread_only=unread_only,
        limit=limit,
        offset=offset,
    )
    return success(
        {
            "notifications": items,
            "unread_count": unread_count(connection, user["id"], app_id=app_id),
            "total": count_notifications(
                connection, user["id"], app_id=app_id, unread_only=unread_only
            ),
            "limit": limit,
            "offset": offset,
        }
    )


@notifications_api.get("/unread-count")
@login_required
def count() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    app_id = str(request.args.get("app_id") or "").strip() or None
    return success(
        {"unread_count": unread_count(get_db(), user["id"], app_id=app_id)}
    )


@notifications_api.post("/read-all")
@login_required
def read_all() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    app_id = str(payload.get("app_id") or request.args.get("app_id") or "").strip() or None
    connection = get_db()
    with transaction(connection):
        updated = mark_all_read(connection, user["id"], app_id=app_id)
    return success({"updated": updated})


@notifications_api.post("/<notification_id>/read")
@login_required
def read(notification_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        notification = mark_read(connection, notification_id, user["id"])
    return success({"notification": notification})
