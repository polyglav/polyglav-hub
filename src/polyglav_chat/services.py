from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.errors import ApiError

SCOPES = ("app", "global", "web", "none")
REQUESTED_TITLE = "New chat"


def session_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "user_id": row["user_id"],
        "title": row["title"],
        "scope": row["scope"],
        "context_app_id": row["context_app_id"],
        "deleted_at": row["deleted_at"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def turn_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    try:
        tools = json.loads(row["tools_json"] or "[]")
    except (TypeError, ValueError):
        tools = []
    try:
        usage = json.loads(row["usage_json"] or "{}")
    except (TypeError, ValueError):
        usage = {}
    return {
        "id": row["id"],
        "session_id": row["session_id"],
        "user_id": row["user_id"],
        "prompt": row["prompt"],
        "content": row["content"],
        "thinking": row["thinking"],
        "tools": tools,
        "status": row["status"],
        "error": row["error"],
        "usage": usage,
        "cost": float(row["cost"] or 0),
        "model": row["model"],
        "provider": row["provider"],
        "mode": row["mode"],
        "created_at": row["created_at"],
        "finished_at": row["finished_at"],
    }


def list_sessions(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    *,
    query: str = "",
    include_deleted: bool = False,
) -> list[dict[str, Any]]:
    needle = str(query or "").strip().lower()
    sql = (
        "SELECT * FROM chat_sessions WHERE app_id = ? AND user_id = ?"
        + ("" if include_deleted else " AND deleted_at IS NULL")
    )
    params: list[Any] = [app_id, user_id]
    if needle:
        sql += " AND lower(title) LIKE ?"
        params.append(f"%{needle}%")
    sql += " ORDER BY updated_at DESC, created_at DESC"
    return [session_dict(row) or {} for row in connection.execute(sql, params).fetchall()]


def require_session(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
    *,
    include_deleted: bool = False,
) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM chat_sessions WHERE id = ? AND app_id = ? AND user_id = ?",
        (session_id, app_id, user_id),
    ).fetchone()
    if row is None or (not include_deleted and row["deleted_at"] is not None):
        raise ApiError("not_found", "Session not found", 404)
    return row


def create_session(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    *,
    title: Any = None,
    scope: str = "app",
    context_app_id: str | None = None,
) -> dict[str, Any]:
    if scope not in SCOPES:
        raise ApiError("validation_error", "Unknown chat scope", 422, {"field": "scope"})
    clean_title = str(title or "").strip()[:200] or REQUESTED_TITLE
    session_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO chat_sessions
            (id, app_id, app_key, user_id, title, scope, context_app_id, created_at, updated_at)
        VALUES (?, ?, 'chat', ?, ?, ?, ?, ?, ?)
        """,
        (session_id, app_id, user_id, clean_title, scope, context_app_id, now, now),
    )
    return session_dict(require_session(connection, app_id, user_id, session_id)) or {}


def rename_session(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
    title: Any,
) -> dict[str, Any]:
    require_session(connection, app_id, user_id, session_id)
    clean = str(title or "").strip()[:200]
    if not clean:
        raise ApiError("validation_error", "Session title is required", 422, {"field": "title"})
    connection.execute(
        "UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ? AND app_id = ?",
        (clean, now_iso(), session_id, app_id),
    )
    return session_dict(require_session(connection, app_id, user_id, session_id)) or {}


def delete_session(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
) -> dict[str, Any]:
    row = require_session(connection, app_id, user_id, session_id)
    now = now_iso()
    connection.execute(
        "UPDATE chat_sessions SET deleted_at = ?, deleted_by = ?, updated_at = ? WHERE id = ?",
        (now, user_id, now, session_id),
    )
    from polyglav_hub.domain.trash import add_trash_entry
    from flask import has_app_context

    if has_app_context():
        try:
            add_trash_entry(
                connection,
                app_id,
                "chat.session",
                session_id,
                str(row["title"]),
                user_id,
                payload={"deleted_at": now},
            )
        except ApiError:
            pass
    return session_dict(
        require_session(connection, app_id, user_id, session_id, include_deleted=True)
    ) or {}


def restore_session(
    connection: sqlite3.Connection,
    app_id: str,
    session_id: str,
) -> None:
    connection.execute(
        "UPDATE chat_sessions SET deleted_at = NULL, deleted_by = NULL, updated_at = ? WHERE id = ? AND app_id = ?",
        (now_iso(), session_id, app_id),
    )


def purge_session(
    connection: sqlite3.Connection,
    app_id: str,
    session_id: str,
) -> None:
    connection.execute("DELETE FROM chat_turns WHERE app_id = ? AND session_id = ?", (app_id, session_id))
    connection.execute("DELETE FROM chat_sessions WHERE app_id = ? AND id = ?", (app_id, session_id))


def list_turns(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
) -> list[dict[str, Any]]:
    require_session(connection, app_id, user_id, session_id)
    rows = connection.execute(
        "SELECT * FROM chat_turns WHERE app_id = ? AND session_id = ? ORDER BY created_at ASC, rowid ASC",
        (app_id, session_id),
    ).fetchall()
    return [turn_dict(row) or {} for row in rows]


def create_turn(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
    prompt: str,
    *,
    provider: str = "",
    model: str = "",
    mode: str = "read",
) -> dict[str, Any]:
    session = require_session(connection, app_id, user_id, session_id)
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        raise ApiError("validation_error", "Prompt is required", 422, {"field": "prompt"})
    turn_id = new_id()
    now = now_iso()
    connection.execute(
        """
        INSERT INTO chat_turns
            (id, app_id, app_key, session_id, user_id, prompt, status,
             model, provider, mode, created_at)
        VALUES (?, ?, 'chat', ?, ?, ?, 'running', ?, ?, ?, ?)
        """,
        (turn_id, app_id, session_id, user_id, clean_prompt, model, provider, mode, now),
    )
    if str(session["title"]) == REQUESTED_TITLE:
        title = clean_prompt.replace("\n", " ").strip()[:80] or REQUESTED_TITLE
        connection.execute(
            "UPDATE chat_sessions SET title = ?, updated_at = ? WHERE id = ?",
            (title, now, session_id),
        )
    row = connection.execute("SELECT * FROM chat_turns WHERE id = ?", (turn_id,)).fetchone()
    return turn_dict(row) or {}


def update_turn(
    connection: sqlite3.Connection,
    app_id: str,
    turn_id: str,
    *,
    content: str | None = None,
    thinking: str | None = None,
    tools: list[dict[str, Any]] | None = None,
    status: str | None = None,
    error: str | None = None,
    usage: dict[str, Any] | None = None,
    cost: float | None = None,
) -> dict[str, Any]:
    row = connection.execute(
        "SELECT * FROM chat_turns WHERE id = ? AND app_id = ?", (turn_id, app_id)
    ).fetchone()
    if row is None:
        raise ApiError("not_found", "Turn not found", 404)
    connection.execute(
        """
        UPDATE chat_turns SET
            content = ?, thinking = ?, tools_json = ?, status = ?, error = ?,
            usage_json = ?, cost = ?, finished_at = ?
        WHERE id = ? AND app_id = ?
        """,
        (
            row["content"] if content is None else content,
            row["thinking"] if thinking is None else thinking,
            row["tools_json"] if tools is None else json.dumps(tools, sort_keys=True),
            row["status"] if status is None else status,
            row["error"] if error is None else error,
            row["usage_json"] if usage is None else json.dumps(usage, sort_keys=True),
            row["cost"] if cost is None else float(cost),
            row["finished_at"] if status in (None, "running") else now_iso(),
            turn_id,
            app_id,
        ),
    )
    updated = connection.execute("SELECT * FROM chat_turns WHERE id = ?", (turn_id,)).fetchone()
    return turn_dict(updated) or {}


def export_session(
    connection: sqlite3.Connection,
    app_id: str,
    user_id: str,
    session_id: str,
    fmt: str = "json",
) -> dict[str, Any] | str:
    session = session_dict(require_session(connection, app_id, user_id, session_id)) or {}
    turns = list_turns(connection, app_id, user_id, session_id)
    if fmt == "json":
        return {"session": session, "turns": turns}
    if fmt != "md":
        raise ApiError("validation_error", "Unsupported export format", 422, {"field": "format"})
    lines = [f"# {session.get('title', 'Chat')}", ""]
    for turn in turns:
        lines.append(f"## User")
        lines.append(turn["prompt"])
        lines.append("")
        lines.append(f"## Polyglav")
        lines.append(turn["content"] or "")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


PROFILE_FIELDS = (
    "provider",
    "base_url",
    "model",
    "mode",
    "system_prompt",
    "temperature",
    "max_tokens",
    "reasoning",
    "web_search",
    "handoffs_enabled",
    "team_creation_enabled",
    "handoff_permission",
    "catalog_permission",
)
PERMISSION_VALUES = ("allow", "ask", "deny")


def profile_defaults() -> dict[str, Any]:
    try:
        from polyglav.config import DEFAULT_CONFIG

        return {
            "temperature": float(DEFAULT_CONFIG.get("temperature", 0.7)),
            "max_tokens": int(DEFAULT_CONFIG.get("max_tokens", 8192)),
            "reasoning": str(DEFAULT_CONFIG.get("reasoning", "auto")),
        }
    except Exception:
        return {"temperature": 0.7, "max_tokens": 8192, "reasoning": "auto"}


_PROVIDER_OPTIONS_CACHE: list[dict[str, Any]] | None = None


def provider_options() -> list[dict[str, Any]]:
    global _PROVIDER_OPTIONS_CACHE
    if _PROVIDER_OPTIONS_CACHE is not None:
        return [dict(item) for item in _PROVIDER_OPTIONS_CACHE]
    classes: dict[str, Any] = {}
    try:
        from polyglav.config import Config
        from polyglav.plugins.manager import PluginManager
        from polyglav.providers import PROVIDERS

        classes.update(PROVIDERS)
        manager = PluginManager(Config())
        manager.load()
        classes.update(manager.provider_classes())
    except Exception:
        classes = {}
    if not classes:
        classes = {
            "openai-compatible": None,
            "openai": None,
            "anthropic": None,
            "groq": None,
            "ollama": None,
            "opencode": None,
            "opencode-go": None,
        }
    order = [
        "openai-compatible",
        "openai",
        "anthropic",
        "groq",
        "ollama",
        "opencode",
        "opencode-go",
    ]
    keys = [key for key in order if key in classes] + sorted(
        key for key in classes if key not in order
    )
    options = []
    for key in keys:
        cls = classes.get(key)
        options.append(
            {
                "key": key,
                "label": key,
                "base_url": str(getattr(cls, "DEFAULT_BASE_URL", "") or ""),
                "default_model": str(getattr(cls, "DEFAULT_MODEL", "") or ""),
                "requires_base_url": key == "openai-compatible",
            }
        )
    _PROVIDER_OPTIONS_CACHE = options
    return [dict(item) for item in options]


PROVIDER_PLUGIN_KEYS = {
    "openai": "polyglav-core-openai",
    "anthropic": "polyglav-core-anthropic",
    "groq": "polyglav-core-groq",
    "ollama": "polyglav-core-ollama",
    "opencode": "polyglav-core-opencode",
    "opencode-go": "polyglav-core-opencode",
}


def ensure_provider_plugin(config: Any, provider: str) -> None:
    key = PROVIDER_PLUGIN_KEYS.get(str(provider or "").strip())
    if not key or not hasattr(config, "apply"):
        return
    plugins = [str(item) for item in (config.get("plugins") or [])]
    if key not in plugins:
        plugins.append(key)
        config.apply("plugins", plugins)


def normalize_model_name(provider: str, model: Any) -> str:
    text = str(model or "").strip()
    if not text or "/" not in text:
        return text
    prefix, rest = text.split("/", 1)
    known = {item["key"] for item in provider_options()}
    if prefix in known and rest:
        return rest
    return text


def _workspace_runtime(data_dir: Any, app_id: str, provider: str = ""):
    from polyglav.config import Config
    from polyglav.embed import Runtime
    from polyglav.ui import NullUI
    from polyglav.workspace import Workspace

    root = Path(str(data_dir)).resolve() / "agents" / str(app_id)
    root.mkdir(parents=True, exist_ok=True)
    global_dir = secret_global_dir(data_dir, app_id)
    config = Config(path=str(root), global_dir=str(global_dir))
    ensure_provider_plugin(config, provider)
    workspace = Workspace(id=str(app_id), root=root, global_dir=global_dir)
    return Runtime.open(
        path=str(root),
        config=config,
        workspace=workspace,
        ui=NullUI(),
        approve_models=True,
    )


def connect_provider(
    data_dir: Any,
    app_id: str,
    provider: str,
    base_url: str = "",
    api_key: str | None = None,
) -> dict[str, Any]:
    name = str(provider or "").strip()
    options = {item["key"]: item for item in provider_options()}
    if not name or name not in options:
        raise ApiError(
            "validation_error",
            f"Unknown provider: {name or 'missing'}",
            422,
            {"field": "provider"},
        )
    base = str(base_url or "").strip() if name == "openai-compatible" else ""
    if name == "openai-compatible" and not base:
        raise ApiError(
            "validation_error",
            "Base URL is required for openai-compatible",
            422,
            {"field": "base_url"},
        )
    key = str(api_key).strip() if api_key is not None else None
    runtime = None
    try:
        runtime = _workspace_runtime(data_dir, app_id, name)
        result = runtime.connect_provider(
            name,
            base_url=base,
            api_key=key if key else None,
        )
    except ValueError as error:
        raise ApiError("validation_error", str(error), 422, {"field": "provider"}) from error
    except Exception as error:  # noqa: BLE001
        return {
            "provider": name,
            "connected": False,
            "message": f"Connection failed: {error}",
            "models": [],
        }
    finally:
        if runtime is not None:
            try:
                runtime.close()
            except Exception:
                pass
    registry_path = secret_global_dir(data_dir, app_id) / ".config" / "polyglav" / "providers.json"
    if registry_path.exists():
        try:
            registry_path.chmod(0o600)
        except OSError:
            pass
    models = [
        normalize_model_name(name, item)
        for item in (result.get("models") or [])
    ]
    return {
        "provider": name,
        "connected": bool(result.get("connected")),
        "message": str(result.get("message") or ""),
        "models": [item for item in models if item],
    }


def provider_models(
    data_dir: Any,
    app_id: str,
    provider: str,
) -> dict[str, Any]:
    name = str(provider or "").strip()
    options = {item["key"]: item for item in provider_options()}
    if not name or name not in options:
        raise ApiError(
            "validation_error",
            f"Unknown provider: {name or 'missing'}",
            422,
            {"field": "provider"},
        )
    runtime = None
    try:
        runtime = _workspace_runtime(data_dir, app_id, name)
        result = runtime.provider_models(name, refresh=True)
    except Exception as error:  # noqa: BLE001
        return {"provider": name, "models": [], "error": str(error)}
    finally:
        if runtime is not None:
            try:
                runtime.close()
            except Exception:
                pass
    return {
        "provider": name,
        "models": [
            normalize_model_name(name, item)
            for item in (result.get("models") or [])
            if normalize_model_name(name, item)
        ],
        "error": str(result.get("error") or ""),
    }


def secret_global_dir(data_dir: Any, app_id: str) -> Any:
    from pathlib import Path

    path = Path(str(data_dir)).resolve() / "secrets" / "apps" / str(app_id)
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:
        pass
    return path


def _secret_registry(data_dir: Any, app_id: str):
    from polyglav.providers.registry import ProviderRegistry

    directory = secret_global_dir(data_dir, app_id)
    registry = ProviderRegistry(global_dir=directory)
    return registry


def secret_configured(data_dir: Any, app_id: str, provider: str) -> bool:
    if not provider:
        return False
    try:
        registry = _secret_registry(data_dir, app_id)
        return bool(registry.api_key_for(provider))
    except Exception:
        return False


def set_secret(data_dir: Any, app_id: str, provider: str, api_key: str) -> None:
    provider = str(provider or "").strip()
    if not provider:
        raise ApiError("validation_error", "Provider is required", 422, {"field": "provider"})
    key = str(api_key or "").strip()
    try:
        registry = _secret_registry(data_dir, app_id)
        if key:
            registry.put(provider, api_key=key)
        else:
            registry.remove(provider)
        if registry.path.exists():
            try:
                registry.path.chmod(0o600)
            except OSError:
                pass
    except Exception as error:  # noqa: BLE001
        raise ApiError("upstream_error", f"Secret storage failed: {error}", 502) from error


def delete_secret(data_dir: Any, app_id: str, provider: str) -> None:
    try:
        registry = _secret_registry(data_dir, app_id)
        registry.remove(str(provider or ""))
    except Exception:
        pass


def _profile_row(connection: sqlite3.Connection, app_id: str) -> sqlite3.Row:
    row = connection.execute(
        "SELECT * FROM chat_agent_profiles WHERE app_id = ? AND app_key = 'chat'",
        (app_id,),
    ).fetchone()
    if row is not None:
        return row
    profile_id = new_id()
    now = now_iso()
    defaults = profile_defaults()
    connection.execute(
        """
        INSERT INTO chat_agent_profiles
            (id, app_id, app_key, provider, temperature, max_tokens, reasoning, created_at, updated_at)
        VALUES (?, ?, 'chat', 'openai-compatible', ?, ?, ?, ?, ?)
        """,
        (
            profile_id,
            app_id,
            defaults["temperature"],
            defaults["max_tokens"],
            defaults["reasoning"],
            now,
            now,
        ),
    )
    return connection.execute(
        "SELECT * FROM chat_agent_profiles WHERE id = ?", (profile_id,)
    ).fetchone()


def get_profile(
    connection: sqlite3.Connection,
    app_id: str,
    *,
    data_dir: Any = None,
) -> dict[str, Any]:
    row = _profile_row(connection, app_id)
    configured = (
        secret_configured(data_dir, app_id, str(row["provider"]))
        if data_dir is not None
        else False
    )
    return {
        "id": row["id"],
        "app_id": row["app_id"],
        "provider": row["provider"],
        "base_url": row["base_url"],
        "model": row["model"],
        "mode": row["mode"],
        "system_prompt": row["system_prompt"],
        "temperature": float(row["temperature"]),
        "max_tokens": int(row["max_tokens"]),
        "reasoning": row["reasoning"],
        "web_search": bool(row["web_search"]),
        "handoffs_enabled": bool(row["handoffs_enabled"]),
        "team_creation_enabled": bool(row["team_creation_enabled"]),
        "handoff_permission": row["handoff_permission"],
        "catalog_permission": row["catalog_permission"],
        "api_key_configured": configured,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def update_profile(
    connection: sqlite3.Connection,
    app_id: str,
    updates: dict[str, Any],
) -> dict[str, Any]:
    if not isinstance(updates, dict):
        raise ApiError("validation_error", "Profile body must be an object", 422)
    row = _profile_row(connection, app_id)
    current = {key: row[key] for key in PROFILE_FIELDS}
    changes: dict[str, Any] = {}
    for key, value in updates.items():
        if key not in PROFILE_FIELDS:
            raise ApiError("validation_error", f"Unknown profile field: {key}", 422, {"field": key})
        if key in {"web_search", "handoffs_enabled", "team_creation_enabled"}:
            if not isinstance(value, bool):
                raise ApiError("validation_error", f"{key} must be a boolean", 422, {"field": key})
            changes[key] = 1 if value else 0
        elif key == "mode":
            clean = str(value or "").strip()
            if clean not in {"read", "write"}:
                raise ApiError("validation_error", "mode must be read or write", 422, {"field": key})
            changes[key] = clean
        elif key in {"handoff_permission", "catalog_permission"}:
            clean = str(value or "").strip()
            if clean not in PERMISSION_VALUES:
                raise ApiError("validation_error", f"{key} must be allow, ask, or deny", 422, {"field": key})
            changes[key] = clean
        elif key == "temperature":
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ApiError("validation_error", "temperature must be a number", 422, {"field": key}) from None
            if number < 0 or number > 2:
                raise ApiError("validation_error", "temperature must be between 0 and 2", 422, {"field": key})
            changes[key] = number
        elif key == "max_tokens":
            if isinstance(value, bool) or not isinstance(value, int) or value < 1 or value > 2000000:
                raise ApiError("validation_error", "max_tokens must be a positive integer", 422, {"field": key})
            changes[key] = value
        elif key == "reasoning":
            clean = str(value or "").strip().lower()
            if clean not in {"off", "auto", "low", "medium", "high"}:
                raise ApiError(
                    "validation_error",
                    "reasoning must be off, auto, low, medium, or high",
                    422,
                    {"field": key},
                )
            changes[key] = clean
        else:
            text = str(value or "").strip()
            if key == "provider" and len(text) > 120:
                raise ApiError("validation_error", "provider is too long", 422, {"field": key})
            if key == "model" and len(text) > 200:
                raise ApiError("validation_error", "model is too long", 422, {"field": key})
            if key == "base_url" and len(text) > 500:
                raise ApiError("validation_error", "base_url is too long", 422, {"field": key})
            if key == "system_prompt" and len(text) > 20000:
                raise ApiError("validation_error", "system_prompt is too long", 422, {"field": key})
            changes[key] = text
    if "model" in changes or "provider" in changes:
        effective_provider = str(changes.get("provider", row["provider"]) or "")
        effective_model = str(changes.get("model", row["model"]) or "")
        if effective_provider and effective_model:
            changes["model"] = normalize_model_name(effective_provider, effective_model)
    if changes:
        assignments = ", ".join(f"{key} = ?" for key in changes)
        values = list(changes.values())
        connection.execute(
            f"UPDATE chat_agent_profiles SET {assignments}, updated_at = ? WHERE id = ?",
            (*values, now_iso(), row["id"]),
        )
        row = connection.execute(
            "SELECT * FROM chat_agent_profiles WHERE id = ?", (row["id"],)
        ).fetchone()
    return get_profile(connection, app_id)


def check_profile_connection(
    profile: dict[str, Any],
    *,
    api_key_configured: bool = False,
) -> dict[str, Any]:
    provider = str(profile.get("provider") or "").strip()
    model = str(profile.get("model") or "").strip()
    if not provider or not model:
        return {"connected": False, "message": "Provider and model are required."}
    if not api_key_configured and provider not in {"ollama", "openai-compatible"}:
        return {"connected": False, "message": "API key is not configured."}
    return {"connected": True, "message": "Provider settings are complete."}
