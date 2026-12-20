from __future__ import annotations

import calendar
import datetime as dt
from typing import Any

from flask import Blueprint, abort, flash, redirect, render_template, request
from polyglav_hub.i18n import t

from polyglav_databases import queries, references, revisions, services, trash
from polyglav_hub.auth import client_ip, current_user, user_agent
from polyglav_hub.db import get_db, transaction
from polyglav_hub.domain.audit import write_audit
from polyglav_hub.domain.comments import list_comments
from polyglav_hub.domain.permissions import can
from polyglav_hub.domain.revisions import get_revision, promote_revision, restore_revision
from polyglav_hub.errors import ApiError
from polyglav_hub.web import web_login_required
from polyglav_hub.web.apps import load_web_app

databases_app_web = Blueprint("databases_app_web", __name__)


def _audit(
    connection,
    user_id: str,
    action: str,
    entity_type: str,
    entity_id: str,
    app_id: str,
    details: dict[str, Any] | None = None,
) -> None:
    write_audit(
        connection,
        user_id,
        action,
        entity_type,
        entity_id,
        app_id=app_id,
        details=details or {},
        ip_address=client_ip(),
        user_agent=user_agent(),
    )


def mention_users(connection, app_id: str) -> list[dict[str, str]]:
    rows = connection.execute(
        """
        SELECT users.email, users.display_name
        FROM memberships JOIN users ON users.id = memberships.user_id
        WHERE memberships.app_id = ?
        ORDER BY users.display_name ASC, users.email ASC
        LIMIT 50
        """,
        (app_id,),
    ).fetchall()
    return [
        {"email": str(row["email"]), "display_name": str(row["display_name"])}
        for row in rows
    ]


def _relation_options(
    connection, app_id: str, attributes: list[dict[str, Any]]
) -> dict[str, list[dict[str, str]]]:
    result: dict[str, list[dict[str, str]]] = {}
    for attr in attributes:
        if attr["type"] != "relation":
            continue
        target_id = str(attr["config"].get("database_id") or "")
        try:
            raw = services.load_raw_records(connection, app_id, target_id)
        except ApiError:
            raw = []
        result[str(attr["key"])] = [
            {"id": str(item["id"]), "title": str(item["title"])}
            for item in raw[:200]
        ]
    return result


def _view_fields(
    attributes: list[dict[str, Any]], view_config: dict[str, Any], view_type: str
) -> list[dict[str, Any]]:
    attr_by_key = {str(attr["key"]): attr for attr in attributes}
    keys = []
    if view_type == "gallery" and view_config.get("gallery_fields"):
        keys = [str(key) for key in view_config.get("gallery_fields") or []]
    elif view_config.get("fields"):
        keys = [str(key) for key in view_config.get("fields") or []]
    if keys:
        return [attr_by_key[key] for key in keys if key in attr_by_key]
    order = [str(key) for key in view_config.get("field_order") or []]
    if order:
        ordered = [attr_by_key[key] for key in order if key in attr_by_key]
        seen = {str(attr["key"]) for attr in ordered}
        return ordered + [attr for attr in attributes if str(attr["key"]) not in seen]
    return attributes


def _field_manager_fields(
    attributes: list[dict[str, Any]], config: dict[str, Any]
) -> list[dict[str, Any]]:
    attr_by_key = {str(attr["key"]): attr for attr in attributes}
    order = [str(key) for key in config.get("field_order") or []]
    ordered = [attr_by_key[key] for key in order if key in attr_by_key]
    seen = {str(attr["key"]) for attr in ordered}
    ordered += [attr for attr in attributes if str(attr["key"]) not in seen]
    configured = bool(config.get("fields"))
    visible = set(str(key) for key in config.get("fields") or []) if configured else set(attr_by_key)
    return [
        {**attr, "visible": str(attr["key"]) in visible}
        for attr in ordered
    ]


def _calendar_context(
    records: list[dict[str, Any]],
    date_field: str,
    month_raw: str | None = None,
):
    today = dt.date.today()
    raw_month = str(month_raw or "").strip()
    if not raw_month:
        month_raw = str(request.args.get("month") or today.strftime("%Y-%m"))
    try:
        year_text, month_text = month_raw.split("-", 1)
        year, month = int(year_text), int(month_text)
        month_start = dt.date(year, month, 1)
    except (TypeError, ValueError):
        month_start = dt.date(today.year, today.month, 1)
    by_date: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        value = str((record.get("values") or {}).get(date_field) or "")
        if value:
            by_date.setdefault(value, []).append(record)
    weeks = []
    for week in calendar.Calendar(firstweekday=0).monthdatescalendar(
        month_start.year, month_start.month
    ):
        days = []
        for day in week:
            iso = day.isoformat()
            days.append(
                {
                    "date": day,
                    "iso": iso,
                    "current": day.month == month_start.month,
                    "records": by_date.get(iso, []),
                }
            )
        weeks.append(days)
    previous = (month_start - dt.timedelta(days=1)).replace(day=1)
    following = (month_start + dt.timedelta(days=32)).replace(day=1)
    return {
        "weeks": weeks,
        "month": month_start.strftime("%Y-%m"),
        "month_label": month_start.strftime("%B %Y"),
        "previous_month": previous.strftime("%Y-%m"),
        "next_month": following.strftime("%Y-%m"),
    }


def _board_context(
    records: list[dict[str, Any]],
    attributes: list[dict[str, Any]],
    group_by: str,
) -> dict[str, Any]:
    attr = next((item for item in attributes if item["key"] == group_by), None)
    options = list((attr or {}).get("config", {}).get("options") or [])
    groups = []
    for option in options:
        groups.append(
            {
                "value": option,
                "records": [
                    record
                    for record in records
                    if str((record.get("values") or {}).get(group_by) or "") == option
                ],
            }
        )
    unassigned = [
        record
        for record in records
        if str((record.get("values") or {}).get(group_by) or "") not in set(options)
    ]
    if unassigned:
        groups.append({"value": "", "records": unassigned})
    return {"groups": groups}




@databases_app_web.post("/a/<slug>/databases")
@web_login_required
def create_database(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            title = str(request.form.get("title") or "").strip() or t("databases.untitled")
            database = services.create_database(
                connection,
                app_data["id"],
                user["id"],
                title,
                icon=request.form.get("icon") or "database",
                description=request.form.get("description") or "",
            )
            _audit(
                connection,
                user["id"],
                "database.created",
                "database",
                database["id"],
                app_data["id"],
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}")
    return redirect(f"/a/{slug}/databases/{database['id']}")


@databases_app_web.post("/a/<slug>/databases/<database_id>/delete")
@web_login_required
def delete_database(slug: str, database_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            trash.delete_database(connection, app_data["id"], database_id, user["id"])
            _audit(
                connection,
                user["id"],
                "database.deleted",
                "database",
                database_id,
                app_data["id"],
            )
    except ApiError as error:
        flash(error.message, "error")
    else:
        flash("Database moved to Trash.", "success")
    return redirect(f"/a/{slug}")


def _record_page_context(
    connection,
    app_data: dict[str, Any],
    database_detail: dict[str, Any],
    record_id: str | None,
    *,
    is_new: bool,
):
    database = database_detail["database"]
    attributes = database_detail["attributes"]
    user = current_user()
    assert user is not None
    selected_record = None
    if record_id and not is_new:
        try:
            selected_record = services.get_record(
                connection, app_data["id"], record_id, user["id"]
            )
        except ApiError:
            abort(404)
        if selected_record["database_id"] != database["id"]:
            abort(404)
    relation_options = _relation_options(connection, app_data["id"], attributes)
    page_options = references.list_accessible_pages(
        connection, user["id"], limit=100
    )
    if selected_record is not None:
        known = {(item["app_id"], item["page_id"]) for item in page_options}
        for attr in attributes:
            if attr["type"] != "page_reference":
                continue
            for ref in (selected_record.get("values") or {}).get(str(attr["key"]), []) or []:
                if isinstance(ref, dict) and not ref.get("unavailable"):
                    pair = (str(ref.get("app_id") or ""), str(ref.get("page_id") or ""))
                    if pair[0] and pair[1] and pair not in known:
                        known.add(pair)
                        page_options.append(
                            {
                                "app_id": pair[0],
                                "app_name": "",
                                "app_slug": "",
                                "page_id": pair[1],
                                "title": str(ref.get("title") or pair[1]),
                                "url": str(ref.get("url") or ""),
                            }
                        )
    comments: list[dict[str, Any]] = []
    if selected_record is not None:
        comments = list_comments(
            connection,
            app_data["id"],
            "databases.record",
            selected_record["id"],
            actor_id=user["id"],
        )
    return {
        "selected_record": selected_record,
        "relation_options": relation_options,
        "page_options": page_options,
        "record_comments": comments,
        "mention_users": mention_users(connection, app_data["id"]),
        "mention_pages": [
            {"id": item["page_id"], "title": item["title"]} for item in page_options[:20]
        ],
        "is_new": is_new,
    }


@databases_app_web.get("/a/<slug>/databases/<database_id>")
@web_login_required
def database_view(slug: str, database_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    try:
        detail = services.database_detail(connection, app_data["id"], database_id)
    except ApiError:
        abort(404)
    database = detail["database"]
    attributes = detail["attributes"]
    views = detail["views"]
    requested_view = str(request.args.get("view") or "").strip()
    active_view = next((item for item in views if item["id"] == requested_view), views[0])
    config = active_view["config"]
    records, _view = queries.select_records(
        connection,
        app_data["id"],
        database_id,
        user["id"],
        view_id=active_view["id"],
    )
    record_id = str(request.args.get("record") or "").strip() or None
    is_new = request.args.get("new") == "1"
    open_mode = str(config.get("open_mode") or "side")
    if record_id and open_mode == "full" and not is_new:
        return redirect(
            f"/a/{slug}/databases/{database_id}/records/{record_id}"
        )
    if is_new and open_mode == "full":
        return redirect(f"/a/{slug}/databases/{database_id}/records/new")
    record_context = _record_page_context(
        connection,
        app_data,
        detail,
        record_id,
        is_new=is_new,
    )
    view_fields = _view_fields(attributes, config, active_view["type"])
    context: dict[str, Any] = {
        "app": app_data,
        "membership": membership,
        "database": database,
        "attributes": attributes,
        "field_manager_fields": _field_manager_fields(attributes, config),
        "views": views,
        "active_view": active_view,
        "view_fields": view_fields,
        "records": records,
        "total_records": len(records),
        "open_mode": open_mode,
        "can_write": can(str(membership["role"]), "content.write"),
        "relation_databases": [
            {"id": item["id"], "title": item["title"]}
            for item in services.list_databases(connection, app_data["id"])
            if item["id"] != database_id
        ],
        "filter_operators": queries_operator_labels(),
        **record_context,
    }
    if active_view["type"] == "board":
        context["board"] = _board_context(
            records, attributes, str(config.get("group_by") or "")
        )
    elif active_view["type"] == "calendar":
        date_field = str(config.get("date_field") or "")
        selected_date = ""
        if record_id:
            selected_date = str(
                ((record_context.get("selected_record") or {}).get("values") or {}).get(date_field)
                or ""
            ).strip()
        valid_dates = sorted(
            str((record.get("values") or {}).get(date_field) or "").strip()
            for record in records
            if str((record.get("values") or {}).get(date_field) or "").strip()
        )
        focus_date = selected_date or (valid_dates[-1] if valid_dates else "")
        month_raw = str(request.args.get("month") or "").strip()
        if not month_raw and focus_date:
            month_raw = focus_date[:7]
        calendar = _calendar_context(records, date_field, month_raw)
        calendar["focus_date"] = focus_date if focus_date.startswith(calendar["month"]) else ""
        context["calendar"] = calendar
    return render_template("databases_app/database.html", **context)


def queries_operator_labels() -> dict[str, list[tuple[str, str]]]:
    return {
        "text": [
            ("is", "is"), ("is_not", "is not"), ("contains", "contains"),
            ("not_contains", "does not contain"), ("is_empty", "is empty"),
            ("is_not_empty", "is not empty"),
        ],
        "number": [
            ("is", "="), ("is_not", "!="), ("greater_than", ">"),
            ("greater_than_or_equal", ">="), ("less_than", "<"),
            ("less_than_or_equal", "<="), ("is_empty", "is empty"),
            ("is_not_empty", "is not empty"),
        ],
        "checkbox": [("is", "is")],
        "date": [
            ("is", "is"), ("is_before", "before"), ("is_after", "after"),
            ("is_on_or_before", "on or before"), ("is_on_or_after", "on or after"),
            ("is_empty", "is empty"), ("is_not_empty", "is not empty"),
        ],
        "select": [("is", "is"), ("is_not", "is not"), ("is_empty", "is empty"), ("is_not_empty", "is not empty")],
        "multi_select": [("contains", "contains"), ("not_contains", "does not contain"), ("is_empty", "is empty"), ("is_not_empty", "is not empty")],
        "relation": [("has_record", "has record"), ("is_empty", "is empty"), ("is_not_empty", "is not empty")],
        "page_reference": [("has_page", "has page"), ("is_empty", "is empty"), ("is_not_empty", "is not empty")],
    }


@databases_app_web.get("/a/<slug>/databases/<database_id>/records/new")
@web_login_required
def record_new(slug: str, database_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    try:
        detail = services.database_detail(connection, app_data["id"], database_id)
    except ApiError:
        abort(404)
    context = _record_page_context(
        connection, app_data, detail, None, is_new=True
    )
    return render_template(
        "databases_app/record_full.html",
        app=app_data,
        membership=membership,
        database=detail["database"],
        attributes=detail["attributes"],
        active_view=detail["views"][0],
        open_mode="full",
        can_write=can(str(membership["role"]), "content.write"),
        **context,
    )


@databases_app_web.get("/a/<slug>/databases/<database_id>/records/<record_id>")
@web_login_required
def record_full(slug: str, database_id: str, record_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    try:
        detail = services.database_detail(connection, app_data["id"], database_id)
    except ApiError:
        abort(404)
    context = _record_page_context(
        connection, app_data, detail, record_id, is_new=False
    )
    if context["selected_record"] is None:
        abort(404)
    return render_template(
        "databases_app/record_full.html",
        app=app_data,
        membership=membership,
        database=detail["database"],
        attributes=detail["attributes"],
        active_view=detail["views"][0],
        open_mode="full",
        can_write=can(str(membership["role"]), "content.write"),
        **context,
    )


@databases_app_web.get("/a/<slug>/databases/<database_id>/records/<record_id>/history")
@web_login_required
def record_history(slug: str, database_id: str, record_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    revision_id = str(request.args.get("revision") or "").strip()
    if revision_id:
        return redirect(
            f"/a/{slug}/databases/{database_id}/records/{record_id}/history/version/{revision_id}"
        )
    try:
        detail = services.database_detail(connection, app_data["id"], database_id)
        record = services.get_record(connection, app_data["id"], record_id, user["id"])
        if record["database_id"] != database_id:
            abort(404)
        history = revisions.history_records(connection, app_data["id"], record_id, limit=100)
        attributes = detail["attributes"]
    except ApiError:
        abort(404)
    for index, revision in enumerate(history):
        previous = history[index + 1] if index + 1 < len(history) else None
        revision["changes"] = revisions.record_revision_changes(revision, previous, attributes)
    return render_template(
        "databases_app/history.html",
        app=app_data,
        membership=membership,
        database=detail["database"],
        record=record,
        attributes=attributes,
        revisions=history,
        can_write=can(str(membership["role"]), "content.write"),
    )


@databases_app_web.get(
    "/a/<slug>/databases/<database_id>/records/<record_id>/history/version/<revision_id>"
)
@web_login_required
def view_record_version(slug: str, database_id: str, record_id: str, revision_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    try:
        detail = services.database_detail(connection, app_data["id"], database_id)
        record = services.get_record(connection, app_data["id"], record_id, user["id"])
        if record["database_id"] != database_id:
            abort(404)
        history = revisions.history_records(connection, app_data["id"], record_id, limit=200)
        attributes = detail["attributes"]
    except ApiError:
        abort(404)
    selected_revision = None
    selected_changes: list[str] = []
    for index, revision in enumerate(history):
        previous = history[index + 1] if index + 1 < len(history) else None
        changes = revisions.record_revision_changes(revision, previous, attributes)
        if revision["id"] == revision_id:
            selected_revision = revision
            selected_changes = changes
    if selected_revision is None:
        abort(404)
    return render_template(
        "databases_app/version.html",
        app=app_data,
        membership=membership,
        database=detail["database"],
        record=record,
        attributes=attributes,
        revision=selected_revision,
        changes=selected_changes,
        can_write=can(str(membership["role"]), "content.write"),
    )


@databases_app_web.post(
    "/a/<slug>/databases/<database_id>/records/<record_id>/history/mark-major"
)
@web_login_required
def mark_record_major(slug: str, database_id: str, record_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    try:
        record = services.get_record(connection, app_data["id"], record_id, user["id"])
        if record["database_id"] != database_id:
            abort(404)
        with transaction(connection):
            history = revisions.history_records(connection, app_data["id"], record_id, limit=1)
            if not history:
                revisions.snapshot_record(
                    connection,
                    app_data["id"],
                    record_id,
                    user["id"],
                    "version",
                    coalesce=False,
                )
                history = revisions.history_records(
                    connection, app_data["id"], record_id, limit=1
                )
            revision = promote_revision(
                connection,
                app_data["id"],
                history[0]["id"],
                label=str(request.form.get("label") or "").strip(),
            )
            _audit(
                connection,
                user["id"],
                "record.version.marked_major",
                "database_record",
                record_id,
                app_data["id"],
                {"revision_id": revision["id"]},
            )
    except ApiError as error:
        flash(error.message, "error")
    else:
        flash("Version marked major.", "success")
    return redirect(
        f"/a/{slug}/databases/{database_id}/records/{record_id}/history"
    )


@databases_app_web.post(
    "/a/<slug>/databases/<database_id>/records/<record_id>/history/<revision_id>/restore"
)
@web_login_required
def restore_history(slug: str, database_id: str, record_id: str, revision_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    try:
        revision = get_revision(connection, revision_id)
        if (
            revision is None
            or revision["app_id"] != app_data["id"]
            or revision["target_type"] != revisions.REVISION_TARGET
            or revision["target_id"] != record_id
        ):
            raise ApiError("not_found", "Revision not found", 404)
        record = services.get_record(connection, app_data["id"], record_id, user["id"])
        if record["database_id"] != database_id:
            raise ApiError("not_found", "Revision not found", 404)
        with transaction(connection):
            restore_revision(connection, app_data["id"], revision_id, actor_id=user["id"])
            _audit(
                connection,
                user["id"],
                "record.restored",
                "database_record",
                record_id,
                app_data["id"],
                {"revision_id": revision_id},
            )
    except ApiError as error:
        flash(error.message, "error")
    else:
        flash("Record restored.", "success")
    return redirect(f"/a/{slug}/databases/{database_id}/records/{record_id}/history")


@databases_app_web.get("/a/<slug>/databases/<database_id>/design")
@web_login_required
def designer(slug: str, database_id: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    try:
        detail = services.database_detail(connection, app_data["id"], database_id)
    except ApiError:
        abort(404)
    relation_databases = [
        {"id": item["id"], "title": item["title"]}
        for item in services.list_databases(connection, app_data["id"])
        if item["id"] != database_id
    ]
    return render_template(
        "databases_app/designer.html",
        app=app_data,
        membership=membership,
        database=detail["database"],
        attributes=detail["attributes"],
        views=detail["views"],
        relation_databases=relation_databases,
        can_write=can(str(membership["role"]), "content.write"),
    )
