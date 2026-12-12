from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .manifest import ManifestError

CONTRIBUTION_KINDS = (
    "comment_targets",
    "search_indexers",
    "revision_handlers",
    "trash_handlers",
    "export_handlers",
    "notification_channels",
    "tools",
    "widgets",
    "settings_panels",
)


class ExtensionRegistry:
    def __init__(self) -> None:
        self.blueprints: list[dict[str, Any]] = []
        self.template_globals: dict[str, Any] = {}
        self.template_filters: dict[str, Callable[..., Any]] = {}
        self.contributions: dict[str, dict[str, dict[str, Any]]] = {
            kind: {} for kind in CONTRIBUTION_KINDS
        }
        self.loaded_entries: set[str] = set()
        self.package_contributions: dict[str, dict[str, list[str]]] = {}
        self.blueprint_packages: dict[str, str] = {}
        self.errors: list[dict[str, Any]] = []

    def _record(self, package_key: str, kind: str, value: str) -> None:
        self.package_contributions.setdefault(package_key, {}).setdefault(kind, []).append(
            value
        )

    def register_contribution(
        self,
        kind: str,
        key: str,
        value: Any,
        package_key: str,
    ) -> dict[str, Any]:
        if kind not in self.contributions:
            raise ManifestError(f"Unknown contribution kind: {kind}")
        if not key or key in self.contributions[kind]:
            raise ManifestError(f"Duplicate {kind} key: {key}")
        record = {"key": key, "package_key": package_key, "value": value}
        self.contributions[kind][key] = record
        self._record(package_key, kind, key)
        return record

    def register_blueprint(
        self,
        blueprint: Any,
        package_key: str,
        prefix: str = "",
    ) -> None:
        if any(item["blueprint"].name == blueprint.name for item in self.blueprints):
            raise ManifestError(f"Duplicate blueprint name: {blueprint.name}")
        self.blueprints.append(
            {
                "blueprint": blueprint,
                "package_key": package_key,
                "prefix": prefix,
            }
        )
        self.blueprint_packages[blueprint.name] = package_key
        self._record(package_key, "blueprints", blueprint.name)

    def list_contributions(self, kind: str) -> list[dict[str, Any]]:
        return list(self.contributions.get(kind, {}).values())

    def get_contribution(self, kind: str, key: str) -> dict[str, Any] | None:
        return self.contributions.get(kind, {}).get(key)

    def clear_package(self, package_key: str) -> None:
        owned = self.package_contributions.pop(package_key, {})
        for kind, keys in owned.items():
            if kind == "blueprints":
                for key in keys:
                    self.blueprint_packages.pop(key, None)
                self.blueprints = [
                    item for item in self.blueprints if item["package_key"] != package_key
                ]
            elif kind == "globals":
                for key in keys:
                    self.template_globals.pop(key, None)
            elif kind == "filters":
                for key in keys:
                    self.template_filters.pop(key, None)
            elif kind in self.contributions:
                for key in keys:
                    self.contributions[kind].pop(key, None)
        self.loaded_entries.discard(package_key)


class ExtensionContext:
    def __init__(self, registry: ExtensionRegistry, package_key: str) -> None:
        self.registry = registry
        self.package_key = package_key

    @staticmethod
    def _key(value: Any, kind: str) -> str:
        if isinstance(value, Mapping):
            key = str(value.get("key") or value.get("name") or "")
        else:
            key = str(getattr(value, "key", getattr(value, "name", "")))
        if not key:
            raise ManifestError(f"{kind} requires a key")
        return key

    def add_blueprint(self, blueprint: Any, prefix: str = "") -> None:
        self.registry.register_blueprint(blueprint, self.package_key, prefix)

    def add_template_globals(self, values: Mapping[str, Any]) -> None:
        for key, value in values.items():
            if key in self.registry.template_globals:
                raise ManifestError(f"Duplicate template global: {key}")
            self.registry.template_globals[str(key)] = value
            self.registry._record(self.package_key, "globals", str(key))

    def add_template_filter(self, name: str, function: Callable[..., Any]) -> None:
        if not name or name in self.registry.template_filters:
            raise ManifestError(f"Duplicate template filter: {name}")
        self.registry.template_filters[name] = function
        self.registry._record(self.package_key, "filters", name)

    def _add(self, kind: str, value: Any, key: str | None = None) -> None:
        self.registry.register_contribution(
            kind,
            key or self._key(value, kind),
            value,
            self.package_key,
        )

    def add_comment_target(self, handler: Any, *, key: str | None = None) -> None:
        self._add("comment_targets", handler, key)

    def add_search_indexer(self, indexer: Any, *, key: str | None = None) -> None:
        self._add("search_indexers", indexer, key)

    def add_revision_handler(self, handler: Any, *, key: str | None = None) -> None:
        self._add("revision_handlers", handler, key)

    def add_trash_handler(self, handler: Any, *, key: str | None = None) -> None:
        self._add("trash_handlers", handler, key)

    def add_export_handler(self, handler: Any, *, key: str | None = None) -> None:
        self._add("export_handlers", handler, key)

    def add_notification_channel(self, channel: Any, *, key: str | None = None) -> None:
        self._add("notification_channels", channel, key)

    def add_tool(self, tool: Any, *, key: str | None = None) -> None:
        self._add("tools", tool, key)

    def add_widget(self, widget: Any, *, key: str | None = None) -> None:
        self._add("widgets", widget, key)

    def add_settings_panel(self, panel: Any, *, key: str | None = None) -> None:
        self._add("settings_panels", panel, key)
