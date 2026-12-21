from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from flask import Blueprint, Response, current_app, jsonify, request, stream_with_context
from markupsafe import Markup

from polyglav_hub.auth import (
    app_module_required,
    app_required,
    client_ip,
    current_user,
    login_required,
    user_agent,
)
from polyglav_hub.db import connect, get_db, transaction
from polyglav_hub.domain.apps import get_app, get_app_by_definition, list_apps_for_user
from polyglav_hub.domain.audit import write_audit
from polyglav_hub.domain.permissions import app_access, can
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.catalog import get_app_definition
from polyglav_hub.extensions.runtime import package_is_active
from polyglav_hub.api.responses import success

from . import services, tool_bridge
from .events import make_event
from .runtime import get_turn, start_turn

chat_api = Blueprint("chat_api", __name__)


def _json_payload() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Request body must be an object", 422)
    return payload


def _profile_for_context(
    connection: sqlite3.Connection,
    context_app_id: str | None,
    scope: str,
) -> dict[str, Any]:
    data_dir = current_app.config.get("DATA_DIR")
    candidates: list[str] = []
    if context_app_id:
        candidates.append(context_app_id)
    poly_row = get_app_by_definition(connection, "polyglav")
    if poly_row is not None:
        candidates.insert(0 if scope != "app" else 1, str(poly_row["id"]))
    for app_id in candidates:
        try:
            if connection.execute("SELECT 1 FROM chat_agent_profiles WHERE app_id = ?", (app_id,)).fetchone():
                return services.get_profile(connection, app_id, data_dir=data_dir)
        except sqlite3.OperationalError:
            return {}
    if not candidates:
        return {}
    return services.get_profile(connection, candidates[0], data_dir=data_dir)


def _owned_turn(turn_id: str, user_id: str):
    turn = get_turn(turn_id)
    if turn is None or turn.user_id != user_id:
        raise ApiError("not_found", "Turn not found", 404)
    return turn


def _event_response(turn) -> Response:
    after = request.args.get("after", "0")
    try:
        after_seq = max(0, int(after))
    except ValueError:
        after_seq = 0

    def generate():
        for event in turn.stream(after=after_seq, heartbeat=15.0):
            if event.get("type") == "heartbeat":
                yield ": heartbeat\n\n"
                continue
            yield f"id: {event.get('seq', 0)}\nevent: {event.get('type', 'message')}\ndata: {json.dumps(event, sort_keys=True)}\n\n"

    response = Response(stream_with_context(generate()), mimetype="text/event-stream")
    response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Accel-Buffering"] = "no"
    return response


def _finish_persist(database_path: str, app_id: str, turn_id: str, record) -> None:
    status = record.status if record.status in {"done", "error", "cancelled"} else "error"
    connection = connect(database_path)
    try:
        with transaction(connection):
            services.update_turn(
                connection,
                app_id,
                turn_id,
                content=record.content,
                thinking=record.thinking,
                tools=record.tools,
                status=status,
                error=record.error,
                usage=record.usage,
                cost=record.cost,
            )
    except Exception:
        pass
    finally:
        connection.close()


@chat_api.get("/api/v1/chat/tools")
@login_required
def list_scope_tools() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    scope = str(request.args.get("scope") or "all")
    app_id = str(request.args.get("app_id") or "").strip() or None
    return success(
        {
            "tools": tool_bridge.list_tools(get_db(), user["id"], scope, app_id),
            "scope": scope,
        }
    )


@chat_api.post("/api/v1/chat/assistant/turns")
@login_required
def assistant_turn_start() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _json_payload()
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt:
        raise ApiError("validation_error", "Prompt is required", 422, {"field": "prompt"})
    scope = str(payload.get("scope") or "all").strip()
    if scope not in {"app", "all", "web", "none"}:
        raise ApiError("validation_error", "Unknown chat scope", 422, {"field": "scope"})
    connection = get_db()
    context_app_id = None
    context: dict[str, Any] = {"data_dir": current_app.config.get("DATA_DIR")}
    if scope == "app":
        context_app_id = str(payload.get("app_id") or "").strip()
        if not context_app_id:
            raise ApiError("validation_error", "app_id is required for app scope", 422, {"field": "app_id"})
        app_row = get_app(connection, context_app_id)
        if app_row is None:
            raise ApiError("not_found", "App not found", 404)
        app_access(connection, context_app_id, user["id"], "app.read")
        if not package_is_active(connection, "chat"):
            raise ApiError("not_found", "Chat is unavailable", 404)
        definition = get_app_definition(connection, str(app_row["definition_key"]))
        context["app_id"] = context_app_id
        context["app_slug"] = str(app_row["slug"])
        context["app_name"] = str(app_row["name"])
        context["definition_key"] = str((definition or {}).get("key") or "")
    elif scope == "all":
        context["accessible_apps"] = [
            {"id": item["id"], "name": item["name"], "slug": item["slug"]}
            for item in list_apps_for_user(connection, user["id"])
        ]
    elif scope == "none":
        context["no_context"] = True
    profile = _profile_for_context(connection, context_app_id, scope)
    turn = start_turn(
        prompt=prompt,
        scope=scope,
        context_app_id=context_app_id,
        owner_app_id=context_app_id or (profile.get("app_id") if profile else None),
        user_id=user["id"],
        profile=profile,
        extra=context,
    )
    return success({"turn": {"id": turn.turn_id, "status": "running", "scope": scope, "context_app_id": context_app_id}}, 202)


@chat_api.get("/api/v1/chat/assistant/turns/<turn_id>")
@login_required
def assistant_turn_show(turn_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    turn = _owned_turn(turn_id, user["id"])
    return success(
        {
            "turn": {
                "id": turn.turn_id,
                "status": turn.status,
                "scope": turn.scope,
                "content": turn.content,
                "thinking": turn.thinking,
                "tools": turn.tools,
                "usage": turn.usage,
                "cost": turn.cost,
                "error": turn.error,
                "closed": turn.closed,
            }
        }
    )


@chat_api.get("/api/v1/chat/assistant/turns/<turn_id>/events")
@login_required
def assistant_turn_events(turn_id: str) -> Response:
    user = current_user()
    assert user is not None
    turn = _owned_turn(turn_id, user["id"])
    return _event_response(turn)


@chat_api.post("/api/v1/chat/assistant/turns/<turn_id>/cancel")
@login_required
def assistant_turn_cancel(turn_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    turn = _owned_turn(turn_id, user["id"])
    if not turn.cancel():
        raise ApiError("conflict", "Turn is already finished", 409)
    return success({"status": "cancelled", "turn_id": turn.turn_id})


@chat_api.post("/api/v1/chat/assistant/turns/<turn_id>/decisions/<request_id>")
@login_required
def assistant_turn_decision(turn_id: str, request_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    turn = _owned_turn(turn_id, user["id"])
    payload = _json_payload()
    decision = str(payload.get("decision") or "").strip()
    if not turn.resolve_decision(request_id, decision, payload.get("answer")):
        raise ApiError("not_found", "Decision request not found", 404)
    return success({"status": "decided", "request_id": request_id, "decision": decision})


# -- App-scoped chat APIs --

@chat_api.get("/api/v1/apps/<app_id>/chat/sessions")
@app_module_required("chat", "content.read")
def sessions_index(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    items = services.list_sessions(
        get_db(), app_id, user["id"], query=str(request.args.get("q") or "")
    )
    return success({"sessions": items})


@chat_api.post("/api/v1/apps/<app_id>/chat/sessions")
@app_module_required("chat", "content.write")
def sessions_create(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _json_payload()
    context_app_id = str(payload.get("context_app_id") or "").strip() or None
    if context_app_id:
        app_access(get_db(), context_app_id, user["id"], "app.read")
    with transaction(get_db()):
        session = services.create_session(
            get_db(),
            app_id,
            user["id"],
            title=payload.get("title"),
            scope=str(payload.get("scope") or "app"),
            context_app_id=context_app_id,
        )
    return success({"session": session}, 201)


@chat_api.get("/api/v1/apps/<app_id>/chat/sessions/<session_id>")
@app_module_required("chat", "content.read")
def session_show(app_id: str, session_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    session = services.session_dict(
        services.require_session(connection, app_id, user["id"], session_id)
    )
    turns = services.list_turns(connection, app_id, user["id"], session_id)
    return success({"session": session, "turns": turns})


@chat_api.patch("/api/v1/apps/<app_id>/chat/sessions/<session_id>")
@app_module_required("chat", "content.write")
def session_rename(app_id: str, session_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _json_payload()
    with transaction(get_db()):
        session = services.rename_session(
            get_db(), app_id, user["id"], session_id, payload.get("title")
        )
    return success({"session": session})


@chat_api.delete("/api/v1/apps/<app_id>/chat/sessions/<session_id>")
@app_module_required("chat", "content.write")
def session_delete(app_id: str, session_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    with transaction(get_db()):
        session = services.delete_session(get_db(), app_id, user["id"], session_id)
        write_audit(
            get_db(),
            user["id"],
            "chat.session_deleted",
            "chat_session",
            session_id,
            app_id=app_id,
            details={"title": session["title"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"session": session})


@chat_api.post("/api/v1/apps/<app_id>/chat/sessions/<session_id>/restore")
@app_module_required("chat", "content.write")
def session_restore(app_id: str, session_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        services.require_session(connection, app_id, user["id"], session_id, include_deleted=True)
        services.restore_session(connection, app_id, session_id)
    return success({"session": services.session_dict(services.require_session(connection, app_id, user["id"], session_id))})


@chat_api.get("/api/v1/apps/<app_id>/chat/sessions/<session_id>/export")
@app_module_required("chat", "content.read")
def session_export(app_id: str, session_id: str) -> tuple[Response, int] | Response:
    user = current_user()
    assert user is not None
    fmt = str(request.args.get("format") or "json")
    exported = services.export_session(get_db(), app_id, user["id"], session_id, fmt)
    if fmt == "md":
        response = Response(str(exported), mimetype="text/markdown")
        response.headers["Content-Disposition"] = f'attachment; filename="chat-{session_id[:8]}.md"'
        return response
    return success({"document": exported})


@chat_api.post("/api/v1/apps/<app_id>/chat/sessions/<session_id>/turns")
@app_module_required("chat", "content.write")
def session_turn_start(app_id: str, session_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _json_payload()
    prompt = str(payload.get("prompt") or "").strip()
    if not prompt:
        raise ApiError("validation_error", "Prompt is required", 422, {"field": "prompt"})
    connection = get_db()
    session_row = services.require_session(connection, app_id, user["id"], session_id)
    profile = services.get_profile(connection, app_id, data_dir=current_app.config.get("DATA_DIR"))
    with transaction(connection):
        turn = services.create_turn(
            connection,
            app_id,
            user["id"],
            session_id,
            prompt,
            provider=str(profile.get("provider") or ""),
            model=str(profile.get("model") or ""),
            mode=str(profile.get("mode") or "read"),
        )
    context: dict[str, Any] = {
        "data_dir": current_app.config.get("DATA_DIR"),
        "session_id": session_id,
    }
    context_app_id = str(session_row["context_app_id"] or "").strip() or None
    if context_app_id:
        context["app_id"] = context_app_id
    database_path = str(current_app.config["DATABASE"])

    def persist(record) -> None:
        _finish_persist(database_path, app_id, turn["id"], record)

    runtime_turn = start_turn(
        turn_id=turn["id"],
        prompt=prompt,
        scope=str(session_row["scope"] or "all"),
        context_app_id=context_app_id,
        owner_app_id=app_id,
        user_id=user["id"],
        session_id=session_id,
        profile=profile,
        extra=context,
        runner=_runner_for_context(app_id, user["id"], str(session_row["scope"] or "all"), context_app_id),
        on_finished=persist,
    )
    return success({"turn": {"id": runtime_turn.turn_id, "status": "running"}}, 202)


def _runner_for_context(app_id: str, user_id: str, scope: str, context_app_id: str | None):
    """Build a runner that keeps hub context pinned to this app and user."""
    from .runtime import _RUNNER_FACTORY, run_embedded

    factory = _RUNNER_FACTORY or run_embedded
    return factory


@chat_api.get("/api/v1/apps/<app_id>/chat/turns/<turn_id>/events")
@app_module_required("chat", "content.read")
def session_turn_events(app_id: str, turn_id: str) -> Response:
    user = current_user()
    assert user is not None
    turn = get_turn(turn_id)
    if turn is None or turn.user_id != user["id"] or turn.owner_app_id != app_id:
        raise ApiError("not_found", "Turn not found", 404)
    return _event_response(turn)


@chat_api.post("/api/v1/apps/<app_id>/chat/turns/<turn_id>/cancel")
@app_module_required("chat", "content.write")
def session_turn_cancel(app_id: str, turn_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    turn = get_turn(turn_id)
    if turn is None or turn.user_id != user["id"] or turn.owner_app_id != app_id:
        raise ApiError("not_found", "Turn not found", 404)
    if not turn.cancel():
        raise ApiError("conflict", "Turn is already finished", 409)
    return success({"status": "cancelled", "turn_id": turn.turn_id})


@chat_api.post("/api/v1/apps/<app_id>/chat/turns/<turn_id>/decisions/<request_id>")
@app_module_required("chat", "content.write")
def session_turn_decision(app_id: str, turn_id: str, request_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    turn = get_turn(turn_id)
    if turn is None or turn.user_id != user["id"] or turn.owner_app_id != app_id:
        raise ApiError("not_found", "Turn not found", 404)
    payload = _json_payload()
    if not turn.resolve_decision(request_id, str(payload.get("decision") or ""), payload.get("answer")):
        raise ApiError("not_found", "Decision request not found", 404)
    return success({"status": "decided"})


@chat_api.get("/api/v1/apps/<app_id>/chat/profile")
@app_module_required("chat", "content.read")
def profile_show(app_id: str) -> tuple[Response, int]:
    return success(
        {
            "profile": services.get_profile(get_db(), app_id, data_dir=current_app.config.get("DATA_DIR")),
            "providers": services.provider_options(),
            "defaults": services.profile_defaults(),
        }
    )


@chat_api.patch("/api/v1/apps/<app_id>/chat/profile")
@app_required("app.settings.manage")
def profile_update(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _json_payload()
    connection = get_db()
    with transaction(connection):
        profile = services.update_profile(connection, app_id, payload)
        write_audit(
            connection,
            user["id"],
            "chat.profile_updated",
            "chat_profile",
            profile["id"],
            app_id=app_id,
            details={"fields": sorted(payload)},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success(
        {"profile": services.get_profile(connection, app_id, data_dir=current_app.config.get("DATA_DIR"))}
    )


@chat_api.put("/api/v1/apps/<app_id>/chat/profile/secret")
@app_required("app.settings.manage")
def profile_secret(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _json_payload()
    connection = get_db()
    profile = services.get_profile(connection, app_id, data_dir=current_app.config.get("DATA_DIR"))
    provider = str(payload.get("provider") or profile.get("provider") or "").strip()
    services.set_secret(
        current_app.config.get("DATA_DIR"), app_id, provider, str(payload.get("api_key") or "")
    )
    with transaction(connection):
        write_audit(
            connection,
            user["id"],
            "chat.secret_updated",
            "chat_profile",
            profile["id"],
            app_id=app_id,
            details={"provider": provider, "configured": bool(str(payload.get("api_key") or "").strip())},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success(
        {"configured": services.secret_configured(current_app.config.get("DATA_DIR"), app_id, provider)}
    )


@chat_api.delete("/api/v1/apps/<app_id>/chat/profile/secret")
@app_required("app.settings.manage")
def profile_secret_delete(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    profile = services.get_profile(connection, app_id, data_dir=current_app.config.get("DATA_DIR"))
    provider = str(profile.get("provider") or "").strip()
    services.delete_secret(current_app.config.get("DATA_DIR"), app_id, provider)
    with transaction(connection):
        write_audit(
            connection,
            user["id"],
            "chat.secret_deleted",
            "chat_profile",
            profile["id"],
            app_id=app_id,
            details={"provider": provider},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"configured": False})


@chat_api.post("/api/v1/apps/<app_id>/chat/profile/connect")
@app_required("app.settings.manage")
def profile_connect(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _json_payload()
    connection = get_db()
    profile = services.get_profile(
        connection, app_id, data_dir=current_app.config.get("DATA_DIR")
    )
    provider = str(payload.get("provider") or profile.get("provider") or "").strip()
    provider_options = {item["key"]: item for item in services.provider_options()}
    if provider not in provider_options:
        raise ApiError(
            "validation_error",
            f"Unknown provider: {provider or 'missing'}",
            422,
            {"field": "provider"},
        )
    base_url = (
        str(payload.get("base_url") or "").strip()
        if provider == "openai-compatible"
        else ""
    )
    api_key = payload.get("api_key")
    result = services.connect_provider(
        current_app.config.get("DATA_DIR"),
        app_id,
        provider,
        base_url,
        str(api_key) if api_key else None,
    )
    if result.get("connected"):
        with transaction(connection):
            services.update_profile(
                connection,
                app_id,
                {"provider": provider, "base_url": base_url},
            )
            write_audit(
                connection,
                user["id"],
                "chat.provider_connected",
                "chat_profile",
                profile["id"],
                app_id=app_id,
                details={
                    "provider": provider,
                    "base_url_configured": bool(base_url),
                    "models": len(result.get("models") or []),
                },
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    return success({"result": result})


@chat_api.post("/api/v1/apps/<app_id>/chat/profile/models")
@app_required("app.settings.manage")
def profile_models(app_id: str) -> tuple[Response, int]:
    payload = _json_payload()
    profile = services.get_profile(get_db(), app_id, data_dir=current_app.config.get("DATA_DIR"))
    provider = str(payload.get("provider") or profile.get("provider") or "").strip()
    result = services.provider_models(
        current_app.config.get("DATA_DIR"), app_id, provider
    )
    return success({"result": result})


@chat_api.post("/api/v1/apps/<app_id>/chat/profile/test")
@app_required("app.settings.manage")
def profile_test(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    profile = services.get_profile(get_db(), app_id, data_dir=current_app.config.get("DATA_DIR"))
    result = services.connect_provider(
        current_app.config.get("DATA_DIR"),
        app_id,
        str(profile.get("provider") or ""),
        str(profile.get("base_url") or ""),
        None,
    )
    if not result.get("connected"):
        return success({"result": result})
    with transaction(get_db()):
        write_audit(
            get_db(),
            user["id"],
            "chat.provider_tested",
            "chat_profile",
            profile["id"],
            app_id=app_id,
            details={"provider": result.get("provider"), "connected": True},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"result": result})
