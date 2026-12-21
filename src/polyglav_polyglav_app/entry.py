from __future__ import annotations

from pathlib import Path

from flask import render_template, request
from markupsafe import Markup

from polyglav_chat import services as chat_services
from polyglav_hub.auth import current_user, has_app_permission, has_app_permission
from polyglav_hub.db import get_db
from polyglav_hub.web.apps import load_web_app
from polyglav_polyglav_app.web import polyglav_app_web


def _landing(context):
    app_data = context.get("app") or {}
    slug = str(app_data.get("slug") or "")
    return Markup(
        render_template(
            "polyglav_app/landing.html",
            slug=slug,
            app=app_data,
            membership=context.get("membership") or {},
        )
    )


def _sidebar(context):
    app_data = context.get("app") or {}
    slug = str(context.get("slug") or app_data.get("slug") or "")
    if not slug:
        return ""
    user = current_user()
    if user is None:
        return ""
    connection = get_db()
    app_id = str(app_data.get("id") or "")
    if not app_id:
        row = connection.execute(
            "SELECT id FROM apps WHERE slug = ? AND disabled_at IS NULL", (slug,)
        ).fetchone()
        app_id = str(row["id"]) if row else ""
    current_session = ""
    if request.path.startswith(f"/a/{slug}/chat/"):
        current_session = request.path[len(f"/a/{slug}/chat/") :].split("/")[0]
    sessions = []
    if app_id:
        try:
            sessions = chat_services.list_sessions(connection, app_id, user["id"])
        except Exception:
            sessions = []
    return Markup(
        render_template(
            "polyglav_app/sidebar.html",
            slug=slug,
            sessions=sessions,
            current_session=current_session,
        )
    )


def _sidebar_actions(context):
    slug = str(context.get("slug") or "")
    if not slug or not has_app_permission("content.write"):
        return ""
    return Markup(
        render_template("polyglav_app/sidebar_actions.html", slug=slug)
    )


def _head(context):
    slug = str(context.get("slug") or "")
    if not slug:
        return ""
    return Markup(
        f'<link rel="stylesheet" href="/a/{slug}/packages/polyglav-app/static/polyglav-app.css">'
    )


def _foot(context):
    slug = str(context.get("slug") or "")
    if not slug:
        return ""
    return Markup(
        f'<script type="module" src="/a/{slug}/packages/polyglav-app/static/polyglav-app.js"></script>'
    )


def _agent_settings(context):
    app_data = context.get("app") or {}
    if not app_data or str(app_data.get("definition_key") or "") != "polyglav":
        return Markup("")
    if not has_app_permission("app.settings.manage"):
        return Markup("")
    from flask import current_app

    profile = chat_services.get_profile(
        get_db(), str(app_data["id"]), data_dir=current_app.config.get("DATA_DIR")
    )
    return Markup(
        render_template(
            "polyglav_app/agent_settings.html",
            app=app_data,
            profile=profile,
            providers=chat_services.provider_options(),
            defaults=chat_services.profile_defaults(),
        )
    )


def register(context) -> None:
    context.add_blueprint(polyglav_app_web)
    context.add_component("polyglav_agent_settings", _agent_settings)
    context.add_template_namespace("polyglav_app", Path(__file__).parent / "templates")
    context.add_slot("app_landing", _landing, key="polyglav-app.landing")
    context.add_slot("app_sidebar", _sidebar, key="polyglav-app.sidebar")
    context.add_slot("app_sidebar_actions", _sidebar_actions, key="polyglav-app.sidebar_actions")
    context.add_slot("app_head", _head, key="polyglav-app.head")
    context.add_slot("app_foot", _foot, key="polyglav-app.foot")
