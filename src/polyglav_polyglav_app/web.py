from __future__ import annotations

import json
from typing import Any

from flask import Blueprint, Response, flash, redirect, render_template, request
from markupsafe import Markup, escape

from polyglav_chat import services as chat_services
from polyglav_hub.auth import client_ip, current_user, user_agent
from polyglav_hub.db import get_db, transaction
from polyglav_hub.domain.audit import write_audit
from polyglav_hub.domain.permissions import can
from polyglav_hub.errors import ApiError
from polyglav_hub.web import web_login_required
from polyglav_hub.web.apps import load_web_app

polyglav_app_web = Blueprint("polyglav_app_web", __name__)


def render_markdown_safe(value: Any) -> Markup:
    text = str(value or "")
    escaped = str(escape(text))
    blocks = escaped.split("\n\n")
    html: list[str] = []
    for block in blocks:
        lines = block.splitlines()
        if not lines:
            continue
        if lines[0].startswith("# "):
            html.append(f"<h3>{lines[0][2:]}</h3>")
            lines = lines[1:]
            if not lines:
                continue
        if all(line.startswith(("- ", "* ")) for line in lines if line.strip()):
            items = "".join(
                f"<li>{line[2:]}</li>" for line in lines if line.strip()
            )
            html.append(f"<ul>{items}</ul>")
        else:
            html.append("<p>" + "<br>".join(lines) + "</p>")
    return Markup("".join(html))


def _page_context(slug: str, permission: str = "content.read"):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, permission)
    return connection, app_data, membership


@polyglav_app_web.get("/a/<slug>/chat")
@web_login_required
def chat_index(slug: str):
    connection, app_data, membership = _page_context(slug)
    return render_template(
        "polyglav_app/chat.html",
        app=app_data,
        membership=membership,
        session=None,
        turns=[],
        can_write=can(str(membership["role"]), "content.write"),
        render_markdown=render_markdown_safe,
        action_url="",
    )


@polyglav_app_web.get("/a/<slug>/chat/<session_id>")
@web_login_required
def chat_session(slug: str, session_id: str):
    user = current_user()
    assert user is not None
    connection, app_data, membership = _page_context(slug)
    try:
        session_row = chat_services.require_session(
            connection, str(app_data["id"]), user["id"], session_id
        )
        session = chat_services.session_dict(session_row)
        turns = chat_services.list_turns(connection, str(app_data["id"]), user["id"], session_id)
    except ApiError:
        flash("Session not found.", "error")
        return redirect(f"/a/{slug}/chat")
    return render_template(
        "polyglav_app/chat.html",
        app=app_data,
        membership=membership,
        session=session,
        turns=turns,
        can_write=can(str(membership["role"]), "content.write"),
        render_markdown=render_markdown_safe,
        action_url=f"/a/{slug}/chat/{session_id}/rename",
    )


@polyglav_app_web.post("/a/<slug>/chat/new")
@web_login_required
def chat_new(slug: str):
    user = current_user()
    assert user is not None
    connection, app_data, membership = _page_context(slug, "content.write")
    title = str(request.form.get("title") or "").strip() or None
    with transaction(connection):
        session = chat_services.create_session(
            connection, str(app_data["id"]), user["id"], title=title, scope="app", context_app_id=None
        )
    return redirect(f"/a/{slug}/chat/{session['id']}")


@polyglav_app_web.post("/a/<slug>/chat/<session_id>/rename")
@web_login_required
def chat_rename(slug: str, session_id: str):
    user = current_user()
    assert user is not None
    connection, app_data, _membership = _page_context(slug, "content.write")
    try:
        with transaction(connection):
            chat_services.rename_session(
                connection,
                str(app_data["id"]),
                user["id"],
                session_id,
                request.form.get("title"),
            )
            write_audit(
                connection,
                user["id"],
                "chat.session_renamed",
                "chat_session",
                session_id,
                app_id=str(app_data["id"]),
                details={"title": str(request.form.get("title") or "").strip()},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/chat/{session_id}")
    return redirect(f"/a/{slug}/chat/{session_id}")


@polyglav_app_web.post("/a/<slug>/chat/<session_id>/delete")
@web_login_required
def chat_delete(slug: str, session_id: str):
    user = current_user()
    assert user is not None
    connection, app_data, _membership = _page_context(slug, "content.write")
    try:
        with transaction(connection):
            session = chat_services.delete_session(
                connection, str(app_data["id"]), user["id"], session_id
            )
            write_audit(
                connection,
                user["id"],
                "chat.session_deleted",
                "chat_session",
                session_id,
                app_id=str(app_data["id"]),
                details={"title": session["title"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/chat/{session_id}")
    flash("Session deleted.", "success")
    return redirect(f"/a/{slug}/chat")


@polyglav_app_web.post("/a/<slug>/chat/<session_id>/restore")
@web_login_required
def chat_restore(slug: str, session_id: str):
    user = current_user()
    assert user is not None
    connection, app_data, _membership = _page_context(slug, "content.write")
    try:
        chat_services.require_session(
            connection, str(app_data["id"]), user["id"], session_id, include_deleted=True
        )
        with transaction(connection):
            chat_services.restore_session(connection, str(app_data["id"]), session_id)
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/chat")
    flash("Session restored.", "success")
    return redirect(f"/a/{slug}/chat/{session_id}")


@polyglav_app_web.get("/a/<slug>/chat/<session_id>/export")
@web_login_required
def chat_export(slug: str, session_id: str):
    user = current_user()
    assert user is not None
    connection, app_data, _membership = _page_context(slug)
    fmt = str(request.args.get("format") or "json")
    try:
        exported = chat_services.export_session(
            connection, str(app_data["id"]), user["id"], session_id, fmt
        )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/chat/{session_id}")
    if fmt == "md":
        response = Response(str(exported), mimetype="text/markdown")
        response.headers["Content-Disposition"] = (
            f'attachment; filename="chat-{session_id[:8]}.md"'
        )
        return response
    response = Response(
        json.dumps(exported, indent=2, sort_keys=True), mimetype="application/json"
    )
    response.headers["Content-Disposition"] = (
        f'attachment; filename="chat-{session_id[:8]}.json"'
    )
    return response


@polyglav_app_web.post("/a/<slug>/agent-settings")
@web_login_required
def agent_settings_save(slug: str):
    from flask import current_app

    from polyglav_chat import services as chat_services

    user = current_user()
    assert user is not None
    connection, app_data, _membership = _page_context(slug, "app.settings.manage")
    form = request.form
    provider = str(form.get("provider") or "").strip()
    base_url = str(form.get("base_url") or "").strip() if provider == "openai-compatible" else ""
    updates = {
        "provider": provider,
        "base_url": base_url,
        "model": form.get("model"),
        "mode": form.get("mode"),
        "system_prompt": form.get("system_prompt"),
        "temperature": form.get("temperature"),
        "max_tokens": form.get("max_tokens"),
        "reasoning": form.get("reasoning"),
        "web_search": form.get("web_search") == "1",
        "handoffs_enabled": form.get("handoffs_enabled") == "1",
        "team_creation_enabled": form.get("team_creation_enabled") == "1",
        "handoff_permission": form.get("handoff_permission"),
        "catalog_permission": form.get("catalog_permission"),
    }
    try:
        updates["temperature"] = float(updates["temperature"])
    except (TypeError, ValueError):
        flash("temperature must be a number", "error")
        return redirect(f"/a/{slug}/settings")
    try:
        updates["max_tokens"] = int(updates["max_tokens"])
    except (TypeError, ValueError):
        flash("max_tokens must be a positive integer", "error")
        return redirect(f"/a/{slug}/settings")
    api_key = str(form.get("api_key") or "").strip()
    try:
        with transaction(connection):
            chat_services.update_profile(connection, str(app_data["id"]), updates)
            if api_key:
                chat_services.set_secret(
                    current_app.config.get("DATA_DIR"),
                    str(app_data["id"]),
                    str(updates.get("provider") or ""),
                    api_key,
                )
            write_audit(
                connection,
                user["id"],
                "chat.profile_updated",
                "chat_profile",
                str(app_data["id"]),
                app_id=str(app_data["id"]),
                details={
                    "fields": sorted(updates),
                    "api_key_updated": bool(api_key),
                },
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/settings")
    flash("Polyglav settings saved.", "success")
    return redirect(f"/a/{slug}/settings")
