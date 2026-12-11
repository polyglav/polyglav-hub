from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from flask import Flask, current_app, g, has_request_context

from ..db import get_db
from ..errors import ApiError
from .clock import now_iso

EDITABLE_KEYS = (
    "ALLOW_REGISTRATION",
    "BASE_URL",
    "INVITATION_LIFETIME_DAYS",
    "MAX_UPLOAD_BYTES",
    "PASSWORD_MIN_LENGTH",
    "SESSION_LIFETIME_DAYS",
)

_INT_BOUNDS = {
    "INVITATION_LIFETIME_DAYS": (1, 365),
    "MAX_UPLOAD_BYTES": (1048576, 1 << 40),
    "PASSWORD_MIN_LENGTH": (8, 128),
    "SESSION_LIFETIME_DAYS": (1, 365),
}

DEPLOYMENT_KEYS = (
    "HOST",
    "PORT",
    "DATA_DIR",
    "DATABASE",
    "LOG_LEVEL",
    "TRUST_PROXY_HEADERS",
    "SESSION_COOKIE_SECURE",
    "PREFER_SECURE_URLS",
    "WEB_SEARCH_URL",
)


def validate_setting(key: str, value: Any) -> Any:
    if key not in EDITABLE_KEYS:
        raise ApiError(
            "validation_error",
            f"Unknown setting: {key}",
            422,
            {"field": key},
        )
    if key == "ALLOW_REGISTRATION":
        if not isinstance(value, bool):
            raise ApiError(
                "validation_error",
                "ALLOW_REGISTRATION must be a boolean",
                422,
                {"field": key},
            )
        return value
    if key in _INT_BOUNDS:
        low, high = _INT_BOUNDS[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < low or value > high:
            raise ApiError(
                "validation_error",
                f"{key} must be an integer between {low} and {high}",
                422,
                {"field": key},
            )
        return value
    if key == "BASE_URL":
        if not isinstance(value, str) or len(value) > 500:
            raise ApiError(
                "validation_error",
                "BASE_URL must be an HTTP or HTTPS URL",
                422,
                {"field": key},
            )
        clean = value.strip().rstrip("/")
        parsed = urlparse(clean)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ApiError(
                "validation_error",
                "BASE_URL must be an HTTP or HTTPS URL",
                422,
                {"field": key},
            )
        return clean
    raise ApiError("validation_error", "Unsupported setting", 422, {"field": key})


def stored_settings(connection: sqlite3.Connection) -> dict[str, Any]:
    rows = connection.execute("SELECT key, value FROM instance_settings").fetchall()
    values: dict[str, Any] = {}
    for row in rows:
        if row["key"] not in EDITABLE_KEYS:
            continue
        try:
            values[row["key"]] = json.loads(row["value"])
        except (TypeError, ValueError):
            continue
    return values


def load_settings(
    connection: sqlite3.Connection,
    base_config: Mapping[str, Any],
) -> dict[str, Any]:
    result = {key: base_config.get(key) for key in EDITABLE_KEYS}
    for key, value in stored_settings(connection).items():
        try:
            result[key] = validate_setting(key, value)
        except ApiError:
            continue
    return result


def effective_settings(connection: sqlite3.Connection) -> dict[str, Any]:
    return load_settings(connection, current_app.config)


def current_setting(key: str, default: Any = None) -> Any:
    if has_request_context():
        settings = g.get("settings")
        if isinstance(settings, dict) and key in settings:
            return settings[key]
        config = current_app.config
        if key in config:
            return config[key]
        return default
    config = current_app.config
    if key in config:
        return config[key]
    return default


def update_settings(
    connection: sqlite3.Connection,
    actor_id: str,
    updates: Mapping[str, Any],
) -> dict[str, Any]:
    if not isinstance(updates, Mapping):
        raise ApiError("validation_error", "Settings body must be an object", 422)
    validated: dict[str, Any] = {}
    for key, value in updates.items():
        validated[str(key)] = validate_setting(str(key), value)
    now = now_iso()
    for key, value in validated.items():
        connection.execute(
            """
            INSERT INTO instance_settings (key, value, updated_by, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (key, json.dumps(value), actor_id, now),
        )
    return load_settings(connection, current_app.config)


def read_all_settings(connection: sqlite3.Connection) -> dict[str, Any]:
    return effective_settings(connection)


def deployment_summary(config: Mapping[str, Any]) -> dict[str, Any]:
    summary = {key: config.get(key) for key in DEPLOYMENT_KEYS}
    summary["SECRET_KEY"] = "set" if config.get("SECRET_KEY") else "unset"
    summary["WEB_SEARCH_TOKEN"] = "set" if config.get("WEB_SEARCH_TOKEN") else "unset"
    return summary


def init_instance_settings(app: Flask) -> None:
    @app.before_request
    def load_request_settings() -> None:
        database = Path(str(app.config["DATABASE"]))
        if not database.exists():
            g.settings = {key: app.config.get(key) for key in EDITABLE_KEYS}
            return
        try:
            connection = get_db()
            g.settings = load_settings(connection, app.config)
        except sqlite3.Error:
            g.settings = {key: app.config.get(key) for key in EDITABLE_KEYS}
