from __future__ import annotations

from pathlib import Path

import re

from flask import render_template, request
from markupsafe import Markup
from polyglav_hub.db import get_db
from polyglav_pages import services as pages
from polyglav_pages_app.web import build_tree, pages_app_web


def _landing(context):
    app_data = context.get("app") or {}
    membership = context.get("membership") or {}
    from polyglav_hub.domain.permissions import can

    can_write = can(str(membership.get("role") or ""), "content.write")
    app_id = str(app_data.get("id") or "")
    pages_list = []
    if app_id:
        try:
            pages_list = pages.list_pages(get_db(), app_id)
        except Exception:  # noqa: BLE001 - landing remains usable if pages table is unavailable
            pages_list = []
    return Markup(
        render_template(
            "pages_app/landing.html",
            slug=str(app_data.get("slug") or ""),
            pages_list=pages_list,
            can_write=can_write,
        )
    )


def _sidebar(context):
    app_data = context.get("app") or {}
    slug = str(context.get("slug") or app_data.get("slug") or "")
    if not slug:
        return ""
    connection = get_db()
    app_id = str(app_data.get("id") or "")
    if not app_id:
        row = connection.execute(
            "SELECT id FROM apps WHERE slug = ? AND disabled_at IS NULL", (slug,)
        ).fetchone()
        app_id = str(row["id"]) if row else ""
    pages_list = pages.list_pages(connection, app_id) if app_id else []
    match = re.match(r"^/a/[^/]+/pages/([^/]+)", request.path)
    current_id = match.group(1) if match and match.group(1) not in {"settings", "history", "backlinks"} else ""
    membership = context.get("membership") or {}
    from polyglav_hub.domain.permissions import can

    return Markup(
        render_template(
            "pages_app/sidebar.html",
            slug=slug,
            nodes=build_tree(pages_list),
            current_id=current_id,
            can_write=can(str(membership.get("role") or ""), "content.write"),
        )
    )


def _sidebar_actions(context):
    slug = str(context.get("slug") or "")
    if not slug:
        return ""
    membership = context.get("membership") or {}
    from polyglav_hub.domain.permissions import can

    return Markup(
        render_template(
            "pages_app/sidebar_actions.html",
            slug=slug,
            can_write=can(str(membership.get("role") or ""), "content.write"),
        )
    )


def _head(context):
    slug = str(context.get("slug") or "")
    if not slug:
        return ""
    return Markup(
        f'<link rel="stylesheet" href="/a/{slug}/packages/pages-app/static/pages-app.css">'
    )


def register(context) -> None:
    context.add_blueprint(pages_app_web)
    context.add_template_namespace("pages_app", Path(__file__).parent / "templates")
    context.add_slot("app_landing", _landing, key="pages-app.landing")
    context.add_slot("app_sidebar", _sidebar, key="pages-app.sidebar")
    context.add_slot("app_sidebar_actions", _sidebar_actions, key="pages-app.sidebar_actions")
    context.add_slot("app_head", _head, key="pages-app.head")
