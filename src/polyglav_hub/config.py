from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

ENV_PREFIX = "POLYGLAV_HUB_"

DEFAULT_CONFIG: dict[str, Any] = {
    "ALLOW_REGISTRATION": True,
    "AUTH_COOKIE_NAME": "polyglav_hub_session",
    "BASE_URL": "http://127.0.0.1:8080",
    "CSRF_COOKIE_NAME": "polyglav_hub_csrf",
    "DATABASE": "",
    "DATA_DIR": "data",
    "DEBUG": False,
    "HOST": "127.0.0.1",
    "INVITATION_LIFETIME_DAYS": 7,
    "LOG_LEVEL": "INFO",
    "LOGIN_RATE_LIMIT": 5,
    "LOGIN_RATE_WINDOW": 300,
    "MAX_UPLOAD_BYTES": 16777216,
    "PACKAGES_DIRS": [],
    "PASSWORD_MIN_LENGTH": 10,
    "PORT": 8080,
    "PREFER_SECURE_URLS": False,
    "REGISTER_RATE_LIMIT": 3,
    "REGISTER_RATE_WINDOW": 3600,
    "SECRET_KEY": "dev-insecure-change-me",
    "SESSION_COOKIE_NAME": "polyglav_hub_flash",
    "SESSION_COOKIE_SECURE": False,
    "SESSION_LIFETIME_DAYS": 30,
    "TESTING": False,
    "TRUST_PROXY_HEADERS": False,
    "WEB_SEARCH_TOKEN": "",
    "WEB_SEARCH_URL": "",
}

_BOOL_KEYS = {
    "ALLOW_REGISTRATION",
    "DEBUG",
    "PREFER_SECURE_URLS",
    "SESSION_COOKIE_SECURE",
    "TESTING",
    "TRUST_PROXY_HEADERS",
}
_INT_KEYS = {
    "INVITATION_LIFETIME_DAYS",
    "LOGIN_RATE_LIMIT",
    "LOGIN_RATE_WINDOW",
    "MAX_UPLOAD_BYTES",
    "PACKAGES_DIRS",
    "PASSWORD_MIN_LENGTH",
    "PORT",
    "REGISTER_RATE_LIMIT",
    "REGISTER_RATE_WINDOW",
    "SESSION_LIFETIME_DAYS",
}
_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off", ""}


def _coerce(key: str, value: Any) -> Any:
    if key in _BOOL_KEYS and isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in _TRUE_VALUES:
            return True
        if normalized in _FALSE_VALUES:
            return False
        raise ValueError(f"Invalid boolean value for {key}")
    if key in _INT_KEYS and isinstance(value, str):
        return int(value)
    if key == "PACKAGES_DIRS" and isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return value


def _read_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    return {str(key).upper(): value for key, value in data.items()}


def _env_overrides(environ: Mapping[str, str]) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    for name, value in environ.items():
        if not name.startswith(ENV_PREFIX):
            continue
        key = name[len(ENV_PREFIX) :].upper()
        overrides[key] = _coerce(key, value)
    return overrides


def resolve_config_path(
    path: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path | None:
    env = os.environ if environ is None else environ
    if path is not None:
        return Path(path)
    configured = env.get(f"{ENV_PREFIX}CONFIG")
    if configured:
        return Path(configured)
    default = Path("config.toml")
    return default if default.exists() else None


def load_config(
    path: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    env = os.environ if environ is None else environ
    config = dict(DEFAULT_CONFIG)
    config_path = resolve_config_path(path, env)
    if config_path is not None:
        if not config_path.exists():
            raise FileNotFoundError(f"Configuration file not found: {config_path}")
        config.update(_read_toml(config_path))
    config.update(_env_overrides(env))
    if not config["DATABASE"]:
        config["DATABASE"] = str(Path(config["DATA_DIR"]) / "hub.sqlite3")
    return config
