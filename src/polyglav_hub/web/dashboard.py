from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request

from ..auth import current_user
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.dashboard import (
    available_widgets,
    effective_layout,
    has_custom_layout,
    reset_layout,
    save_layout,
    widget_content,
)
from ..errors import ApiError
from . import web_login_required

web_dashboard = Blueprint("web_dashboard", __name__)


@web_dashboard.get("/home")
@web_login_required
def home():
    user = current_user()
    assert user is not None
    connection = get_db()
    registry = current_app.extensions.get("extensions")
    layout = effective_layout(connection, user["id"], registry=registry)
    widgets = []
    for widget in layout:
        if not widget["enabled"]:
            continue
        item = dict(widget)
        item["content"] = widget_content(
            connection, user, widget["key"], registry=registry
        )
        widgets.append(item)
    return render_template(
        "dashboard/home.html",
        widgets=widgets,
        customized=has_custom_layout(connection, user["id"]),
    )


@web_dashboard.get("/home/edit")
@web_login_required
def edit():
    user = current_user()
    assert user is not None
    connection = get_db()
    registry = current_app.extensions.get("extensions")
    return render_template(
        "dashboard/edit.html",
        widgets=effective_layout(connection, user["id"], registry=registry),
        customized=has_custom_layout(connection, user["id"]),
    )


@web_dashboard.post("/home/edit")
@web_login_required
def edit_submit():
    user = current_user()
    assert user is not None
    connection = get_db()
    registry = current_app.extensions.get("extensions")
    try:
        if request.form.get("action") == "reset":
            with transaction(connection):
                reset_layout(connection, user["id"], registry=registry)
                write_audit(
                    connection,
                    user["id"],
                    "dashboard.reset",
                    "dashboard",
                    user["id"],
                )
            flash("Home widgets reset.", "success")
            return redirect("/home")
        available = available_widgets(connection, registry=registry)
        entries: list[tuple[int, int, dict]] = []
        for index, widget in enumerate(available):
            key = widget["key"]
            raw_order = str(request.form.get(f"order-{key}") or "").strip()
            try:
                order = int(raw_order) if raw_order else index + 1
            except ValueError:
                raise ApiError(
                    "validation_error",
                    "Widget order must be a number",
                    422,
                    {"field": f"order-{key}"},
                ) from None
            raw_span = str(request.form.get(f"span-{key}") or widget["default_span"])
            try:
                span = int(raw_span)
            except ValueError:
                span = -1
            entries.append(
                (
                    order,
                    index,
                    {
                        "key": key,
                        "enabled": request.form.get(f"enabled-{key}") == "1",
                        "span": span,
                    },
                )
            )
        widgets = [entry[2] for entry in sorted(entries, key=lambda item: (item[0], item[1]))]
        with transaction(connection):
            save_layout(connection, user["id"], widgets, registry=registry)
            write_audit(
                connection,
                user["id"],
                "dashboard.updated",
                "dashboard",
                user["id"],
                details={"widgets": [item["key"] for item in widgets]},
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect("/home/edit")
    flash("Home widgets saved.", "success")
    return redirect("/home")
