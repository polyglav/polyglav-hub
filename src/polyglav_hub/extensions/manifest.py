from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,61}[a-z0-9]$")
_SETTING_KEY_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_VERSION_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
_CONSTRAINT_RE = re.compile(r"^(>=|<=|==|=|>|<)\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?$")
_API_VERSIONS = {1}
_SETTING_TYPES = {"boolean", "string", "number", "integer"}
_JOIN_POLICIES = {"invite_only", "open"}


class ManifestError(ValueError):
    pass


def validate_key(value: Any, field: str = "key") -> str:
    key = str(value or "").strip()
    if not _KEY_RE.fullmatch(key):
        raise ManifestError(f"{field} must be a lowercase identifier")
    return key


def validate_slug(value: Any, field: str = "slug") -> str:
    slug = str(value or "").strip().lower()
    if not _SLUG_RE.fullmatch(slug):
        raise ManifestError(f"{field} must be 3 to 63 lowercase letters, digits, or dashes")
    return slug


def parse_version(value: Any) -> tuple[int, int, int]:
    text = str(value or "").strip()
    match = _VERSION_RE.fullmatch(text)
    if not match:
        raise ManifestError(f"Invalid semantic version: {text}")
    return int(match.group(1)), int(match.group(2)), int(match.group(3))


def satisfies(version: str, constraint: str) -> bool:
    current = parse_version(version)
    text = str(constraint or "").strip()
    if text in {"", "*"}:
        return True
    clauses = [part.strip() for part in text.split(",") if part.strip()]
    if not clauses:
        raise ManifestError(f"Invalid version constraint: {constraint}")
    for clause in clauses:
        match = _CONSTRAINT_RE.fullmatch(clause)
        if not match:
            raise ManifestError(f"Invalid version constraint: {constraint}")
        operator = match.group(1)
        target = tuple(int(part or 0) for part in match.groups()[1:])
        result = (current > target) - (current < target)
        if operator == ">=" and result < 0:
            return False
        if operator == "<=" and result > 0:
            return False
        if operator == ">" and result <= 0:
            return False
        if operator == "<" and result >= 0:
            return False
        if operator in {"=", "=="} and result != 0:
            return False
    return True


def _text(value: Any, field: str, max_length: int = 500) -> str:
    text = str(value or "").strip()
    if len(text) > max_length:
        raise ManifestError(f"{field} is too long")
    return text


def _relative_asset(value: Any, field: str) -> str:
    text = _text(value, field, 300)
    if not text:
        return ""
    path = Path(text)
    if path.is_absolute() or ".." in path.parts:
        raise ManifestError(f"{field} must be a relative path")
    return str(path)


def _validate_dependencies(value: Any, field: str) -> dict[str, str]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ManifestError(f"{field} must be an object")
    dependencies: dict[str, str] = {}
    for raw_key, raw_constraint in value.items():
        key = validate_key(raw_key, f"{field} key")
        constraint = _text(raw_constraint, f"{field} constraint", 120)
        if not constraint:
            raise ManifestError(f"{field} constraint for {key} is required")
        try:
            satisfies("0.0.0", constraint)
        except ManifestError:
            raise
        dependencies[key] = constraint
    return dependencies


def _validate_setting_value(value: Any, expected: str | None, field: str) -> Any:
    if expected == "boolean" and not isinstance(value, bool):
        raise ManifestError(f"{field} must be a boolean")
    if expected == "string" and not isinstance(value, str):
        raise ManifestError(f"{field} must be a string")
    if expected == "number" and (
        isinstance(value, bool) or not isinstance(value, (int, float))
    ):
        raise ManifestError(f"{field} must be a number")
    if expected == "integer" and (
        isinstance(value, bool) or not isinstance(value, int)
    ):
        raise ManifestError(f"{field} must be an integer")
    return value


def _validate_settings(value: Any) -> dict[str, dict[str, Any]]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ManifestError("App settings metadata must be an object")
    settings: dict[str, dict[str, Any]] = {}
    for raw_key, raw_schema in value.items():
        key = str(raw_key)
        if not _SETTING_KEY_RE.fullmatch(key):
            raise ManifestError(f"Invalid app setting key: {key}")
        if not isinstance(raw_schema, dict):
            raise ManifestError(f"App setting {key} metadata must be an object")
        expected = raw_schema.get("type")
        if expected not in _SETTING_TYPES:
            raise ManifestError(f"Unsupported type for app setting {key}")
        schema: dict[str, Any] = {"type": expected}
        if "default" in raw_schema:
            schema["default"] = _validate_setting_value(
                raw_schema["default"], expected, f"Default for app setting {key}"
            )
        for optional in ("label", "description"):
            if optional in raw_schema:
                schema[optional] = _text(raw_schema[optional], f"{optional} for {key}", 500)
        settings[key] = schema
    return settings


def _validate_nav(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise ManifestError("App navigation must be a list")
    nav: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, dict):
            raise ManifestError("App navigation items must be objects")
        key = validate_key(item.get("key"), "navigation key")
        if key in seen:
            raise ManifestError(f"Duplicate navigation key: {key}")
        seen.add(key)
        label = _text(item.get("label") or key.title(), f"label for navigation {key}", 80)
        route = _text(item.get("route") or item.get("url") or "", f"route for navigation {key}", 200)
        icon = _text(item.get("icon") or "layers", f"icon for navigation {key}", 60)
        nav.append({"key": key, "label": label, "route": route, "icon": icon})
    return nav


def validate_module(raw: Any, *, package_key: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ManifestError("Module definition must be an object")
    key = validate_key(raw.get("key"), "module key")
    name = _text(raw.get("name"), "module name", 120)
    if not name:
        raise ManifestError("Module name is required")
    version = str(raw.get("version") or "").strip()
    parse_version(version)
    capabilities = raw.get("capabilities") or []
    if not isinstance(capabilities, list):
        raise ManifestError("Module capabilities must be a list")
    return {
        "key": key,
        "package_key": package_key,
        "name": name,
        "version": version,
        "description": _text(raw.get("description"), "module description", 1000),
        "capabilities": [_text(item, "capability", 80) for item in capabilities if str(item).strip()],
        "depends_on": _validate_dependencies(raw.get("depends_on"), "Module depends_on"),
        "settings": _validate_settings(raw.get("settings")),
    }


def validate_app_definition(raw: Any, *, package_key: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ManifestError("App definition must be an object")
    key = validate_key(raw.get("key"), "app definition key")
    name = _text(raw.get("name"), "app name", 120)
    if not name:
        raise ManifestError("App name is required")
    version = str(raw.get("version") or "").strip()
    parse_version(version)
    slug = validate_slug(raw.get("slug") or key, "app slug")
    join_policy = str(raw.get("join_policy") or "invite_only").strip()
    if join_policy not in _JOIN_POLICIES:
        raise ManifestError("App join_policy must be invite_only or open")
    permissions = raw.get("permissions") or []
    if not isinstance(permissions, list):
        raise ManifestError("App permissions must be a list")
    return {
        "key": key,
        "package_key": package_key,
        "name": name,
        "slug": slug,
        "version": version,
        "description": _text(raw.get("description"), "app description", 1000),
        "icon": _text(raw.get("icon") or "layers", "icon", 60),
        "join_policy": join_policy,
        "depends_on": _validate_dependencies(raw.get("depends_on"), "App depends_on"),
        "permissions": [_text(item, "permission", 120) for item in permissions if str(item).strip()],
        "settings": _validate_settings(raw.get("settings")),
        "nav": _validate_nav(raw.get("nav")),
    }


def validate_package_manifest(raw: Any, *, source: str = "") -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ManifestError("Package manifest must be an object")
    key = validate_key(raw.get("key"), "package key")
    name = _text(raw.get("name"), "package name", 120)
    if not name:
        raise ManifestError("Package name is required")
    version = str(raw.get("version") or "").strip()
    parse_version(version)
    api_version = raw.get("api_version")
    if isinstance(api_version, bool) or not isinstance(api_version, int) or api_version not in _API_VERSIONS:
        raise ManifestError("Unsupported manifest api_version")
    kernel_version = _text(raw.get("kernel_version") or "*", "kernel_version", 120)
    satisfies("0.0.0", kernel_version)
    entry = _text(raw.get("entry") or "", "entry", 300)
    if ":" not in entry:
        raise ManifestError("Package entry must be a module path and function")
    modules = [validate_module(item, package_key=key) for item in (raw.get("modules") or [])]
    apps = [
        validate_app_definition(item, package_key=key)
        for item in (raw.get("apps") or [])
    ]
    if len(modules) + len(apps) != 1:
        raise ManifestError("A package must declare exactly one module or one app definition")
    return {
        "key": key,
        "name": name,
        "version": version,
        "api_version": api_version,
        "kernel_version": kernel_version,
        "description": _text(raw.get("description"), "description", 1000),
        "icon": _text(raw.get("icon") or "layers", "icon", 60),
        "entry": entry,
        "migrations": _relative_asset(raw.get("migrations"), "migrations"),
        "modules": modules,
        "apps": apps,
        "source": _text(source, "source", 80),
    }


def load_package_manifest(manifest_path: str | Path, *, source: str = "") -> dict[str, Any]:
    path = Path(manifest_path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ManifestError(f"Cannot read manifest: {error}") from error
    return validate_package_manifest(raw, source=source)
