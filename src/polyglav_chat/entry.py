from __future__ import annotations

import re
from pathlib import Path

from flask import has_request_context, render_template, request
from markupsafe import Markup

from polyglav_chat.api import chat_api
from polyglav_chat.portability import (
    collect_documents,
    export_handler,
    trash_handler,
    uninstall_handler,
)
from polyglav_hub.auth import current_user
from polyglav_hub.db import get_db
from polyglav_hub.domain.apps import list_apps_for_user
from polyglav_hub.extensions.catalog import get_app_definition


def _assistant(context):
    if not has_request_context():
        return Markup("")
    user = current_user()
    if user is None:
        return Markup("")
    path = request.path
    if re.match(r"^/a/[^/]+/chat(?:/|$)", path):
        return Markup("")
    app_data = context.get("app") or {}
    slug = str(app_data.get("slug") or "")
    app_id = str(app_data.get("id") or "")
    initial_scope = "app" if app_id else "all"
    context_label = str(app_data.get("name") or "Hub")
    open_chat_url = ""
    try:
        connection = get_db()
        for item in list_apps_for_user(connection, user["id"]):
            if item.get("definition_key") == "polyglav":
                open_chat_url = f"/a/{item['slug']}/chat"
                break
    except Exception:
        open_chat_url = ""
    definition = None
    if app_id:
        try:
            row = get_db().execute(
                "SELECT definition_key FROM apps WHERE id = ?", (app_id,)
            ).fetchone()
            if row is not None:
                definition = get_app_definition(get_db(), str(row["definition_key"]))
        except Exception:
            definition = None
    return Markup(
        render_template(
            "polyglav_chat/assistant.html",
            assistant_app_id=app_id,
            assistant_app_slug=slug,
            assistant_app_name=str(app_data.get("name") or ""),
            assistant_initial_scope=initial_scope,
            assistant_context_label=context_label,
            assistant_open_chat_url=open_chat_url,
            assistant_definition=definition,
        )
    )


def _shell_head(context):
    return Markup('<link rel="stylesheet" href="/packages/chat/static/chat.css">')


def _shell_foot(context):
    return Markup('<script type="module" src="/packages/chat/static/chat.js"></script>')


def register(context) -> None:
    context.add_blueprint(chat_api)
    context.add_template_namespace("polyglav_chat", Path(__file__).parent / "templates")
    context.add_component("chat_assistant", _assistant)
    context.add_slot("shell_head", _shell_head, key="chat.head")
    context.add_slot("shell_foot", _shell_foot, key="chat.foot")
    context.add_trash_handler(trash_handler(), key="chat.session")
    context.add_export_handler(export_handler(), key="chat.data")
    context.add_uninstall_handler(uninstall_handler(), key="chat.cleanup")
    context.add_search_indexer(
        {"key": "chat.sessions", "collect": collect_documents}, key="chat.sessions"
    )
