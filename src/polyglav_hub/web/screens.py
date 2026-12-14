from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request

from ..auth import client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.notifications import list_notifications, mark_all_read, mark_read, unread_count
from ..domain.apps import get_app
from . import web_login_required

web_screens = Blueprint("web_screens", __name__)


def _with_app_names(connection, items: list[dict]) -> list[dict]:
    result = []
    for item in items:
        data = dict(item)
        app_row = get_app(connection, str(item["app_id"]), include_disabled=True) if item["app_id"] else None
        data["app_name"] = app_row["name"] if app_row else None
        result.append(data)
    return result


@web_screens.get("/notifications")
@web_login_required
def notifications():
    user = current_user()
    assert user is not None
    active_filter = request.args.get("filter", "all")
    if active_filter not in {"all", "unread"}:
        active_filter = "all"
    connection = get_db()
    items = _with_app_names(
        connection,
        list_notifications(
            connection,
            user["id"],
            unread_only=active_filter == "unread",
            limit=100,
        ),
    )
    return render_template(
        "screens/notifications.html",
        active_filter=active_filter,
        notifications=items,
        unread_total=unread_count(connection, user["id"]),
    )


@web_screens.post("/notifications/<notification_id>/read")
@web_login_required
def notification_read(notification_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        mark_read(connection, notification_id, user["id"])
    return redirect("/notifications")


@web_screens.post("/notifications/read-all")
@web_login_required
def notifications_read_all():
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        changed = mark_all_read(connection, user["id"])
        if changed:
            write_audit(
                connection,
                user["id"],
                "notifications.read_all",
                "notification",
                user["id"],
                details={"updated": changed},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    flash("All notifications marked read.", "success")
    return redirect("/notifications")
