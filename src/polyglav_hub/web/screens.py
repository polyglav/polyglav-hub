from __future__ import annotations

from flask import Blueprint, current_app, flash, redirect, render_template, request
from markupsafe import Markup, escape

from ..auth import client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.notifications import list_notifications, mark_all_read, mark_read, unread_count
from ..domain.apps import get_app
from ..domain.search import clean_query, search_documents, web_search
from ..domain.permissions import app_access
from ..domain.apps import require_app
from ..domain.trash import list_trash, purge_trash, restore_trash
from ..auth import has_app_permission
from ..errors import ApiError
from .apps import load_web_app
import re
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


def _safe_url(value: str) -> str:
    url = str(value or "").strip()
    if url.startswith("/") or url.startswith("http://") or url.startswith("https://"):
        return url
    return "#"


def _highlight(text: str, query: str) -> Markup:
    raw = str(text or "")
    tokens = [token for token in clean_query(query).split() if token]
    if not tokens:
        return escape(raw)
    pattern = re.compile("(" + "|".join(re.escape(token) for token in tokens) + ")", re.IGNORECASE)
    parts: list[str] = []
    position = 0
    for match in pattern.finditer(raw):
        parts.append(str(escape(raw[position : match.start()])))
        parts.append("<mark>" + str(escape(match.group(0))) + "</mark>")
        position = match.end()
    parts.append(str(escape(raw[position:])))
    return Markup("".join(parts))


def _search_payload(connection, user, query, scope, app):
    if scope == "app" and app is not None:
        results = search_documents(
            connection, query, user_id=user["id"], app_id=app["id"], limit=100
        )
    elif scope == "global":
        results = search_documents(connection, query, user_id=user["id"], limit=100)
    else:
        results = []
    enriched = []
    for item in results:
        app_row = get_app(connection, item["app_id"], include_disabled=True)
        enriched.append(
            {
                **item,
                "url": _safe_url(item["url"]),
                "app_name": app_row["name"] if app_row else "",
                "highlighted_title": _highlight(item["title"], query),
                "highlighted_snippet": _highlight(item["snippet"], query),
            }
        )
    return enriched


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


@web_screens.get("/search")
@web_login_required
def search():
    user = current_user()
    assert user is not None
    query = str(request.args.get("q") or "").strip()
    scope = request.args.get("scope", "global")
    if scope not in {"global", "web"}:
        scope = "global"
    connection = get_db()
    results = _search_payload(connection, user, query, scope, None) if query and scope == "global" else []
    endpoint = str(current_app.config.get("WEB_SEARCH_URL") or "")
    web_results = []
    if query and scope == "web" and endpoint:
        for item in web_search(query, endpoint=endpoint, token=str(current_app.config.get("WEB_SEARCH_TOKEN") or "")):
            web_results.append(
                {
                    **item,
                    "url": _safe_url(item.get("url", "")),
                    "title": _highlight(item.get("title", ""), query),
                    "snippet": _highlight(item.get("snippet", ""), query),
                }
            )
    return render_template(
        "screens/search.html",
        query=query,
        scope=scope,
        app=None,
        has_web_search=bool(endpoint),
        results=results,
        web_results=web_results,
    )


@web_screens.get("/a/<slug>/search")
@web_login_required
def app_search(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug)
    query = str(request.args.get("q") or "").strip()
    scope = request.args.get("scope", "app")
    if scope not in {"app", "global", "web"}:
        scope = "app"
    results = _search_payload(connection, user, query, scope, app_data) if query and scope in {"app", "global"} else []
    endpoint = str(current_app.config.get("WEB_SEARCH_URL") or "")
    web_results = []
    if query and scope == "web" and endpoint:
        for item in web_search(query, endpoint=endpoint, token=str(current_app.config.get("WEB_SEARCH_TOKEN") or "")):
            web_results.append(
                {
                    **item,
                    "url": _safe_url(item.get("url", "")),
                    "title": _highlight(item.get("title", ""), query),
                    "snippet": _highlight(item.get("snippet", ""), query),
                }
            )
    return render_template(
        "screens/search.html",
        query=query,
        scope=scope,
        app=app_data,
        has_web_search=bool(endpoint),
        results=results,
        web_results=web_results,
    )


@web_screens.get("/a/<slug>/trash")
@web_login_required
def app_trash(slug: str):
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug)
    return render_template(
        "screens/trash.html",
        app=app_data,
        items=list_trash(connection, app_data["id"]),
        can_manage=has_app_permission("app.settings.manage"),
    )


@web_screens.post("/a/<slug>/trash/<entry_id>/restore")
@web_login_required
def app_trash_restore(slug: str, entry_id: str):
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.settings.manage")
    with transaction(connection):
        restore_trash(connection, app_data["id"], entry_id)
    flash("Item restored.", "success")
    return redirect(f"/a/{slug}/trash")


@web_screens.post("/a/<slug>/trash/<entry_id>/purge")
@web_login_required
def app_trash_purge(slug: str, entry_id: str):
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.settings.manage")
    with transaction(connection):
        purge_trash(connection, app_data["id"], entry_id)
    flash("Item purged.", "success")
    return redirect(f"/a/{slug}/trash")
