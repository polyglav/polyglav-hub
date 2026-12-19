from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from markupsafe import Markup, escape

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
    "uninstall_handlers",
    "block_types",
    "block_containers",
)


class ExtensionRegistry:
    def __init__(self) -> None:
        self.blueprints: list[dict[str, Any]] = []
        self.template_globals: dict[str, Any] = {}
        self.template_filters: dict[str, Callable[..., Any]] = {}
        self.contributions: dict[str, dict[str, dict[str, Any]]] = {
            kind: {} for kind in CONTRIBUTION_KINDS
        }
        self.slots: dict[str, list[dict[str, Any]]] = {}
        self.components: dict[str, dict[str, Any]] = {}
        self.loaded_entries: set[str] = set()
        self.template_namespaces: list[dict[str, Any]] = []
        self.package_contributions: dict[str, dict[str, list[str]]] = {}
        self.blueprint_packages: dict[str, str] = {}
        self.errors: list[dict[str, Any]] = []
        self._active_checker: Callable[[str], bool] | None = None

    def set_active_checker(self, checker: Callable[[str], bool] | None) -> None:
        self._active_checker = checker

    def is_package_active(self, package_key: str) -> bool:
        if self._active_checker is None:
            return True
        try:
            return bool(self._active_checker(package_key))
        except Exception:  # noqa: BLE001 - hide contributions if state cannot be read
            return False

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

    def register_template_namespace(
        self,
        namespace: str,
        directory: Any,
        package_key: str,
    ) -> dict[str, Any]:
        namespace = str(namespace or "").strip().strip("/")
        if not namespace or any(
            item["namespace"] == namespace for item in self.template_namespaces
        ):
            raise ManifestError(f"Duplicate template namespace: {namespace}")
        root = Path(directory).expanduser().resolve()
        if not root.is_dir():
            raise ManifestError(f"Template directory not found: {root}")
        record = {
            "namespace": namespace,
            "directory": str(root),
            "package_key": package_key,
        }
        self.template_namespaces.append(record)
        self._record(package_key, "template_namespaces", namespace)
        return record

    def active_template_namespaces(self) -> list[dict[str, Any]]:
        return [
            entry
            for entry in self.template_namespaces
            if self.is_package_active(str(entry.get("package_key") or ""))
        ]

    def register_slot(
        self,
        name: str,
        key: str,
        provider: Any,
        package_key: str,
    ) -> dict[str, Any]:
        name = str(name or "").strip()
        key = str(key or "").strip()
        if not name or not key:
            raise ManifestError("Slot and provider keys are required")
        entries = self.slots.setdefault(name, [])
        if any(item["key"] == key and item["package_key"] == package_key for item in entries):
            raise ManifestError(f"Duplicate slot provider: {name}/{key}")
        record = {"name": name, "key": key, "provider": provider, "package_key": package_key}
        entries.append(record)
        self._record(package_key, "slots", f"{name}:{key}")
        return record

    def register_component(
        self,
        name: str,
        provider: Any,
        package_key: str,
    ) -> dict[str, Any]:
        name = str(name or "").strip()
        if not name or name in self.components:
            raise ManifestError(f"Duplicate UI component: {name}")
        record = {"name": name, "provider": provider, "package_key": package_key}
        self.components[name] = record
        self._record(package_key, "components", name)
        return record

    @staticmethod
    def _render_provider(provider: Any, context: dict[str, Any]) -> Markup:
        if callable(provider):
            value = provider(context)
        elif callable(getattr(provider, "render", None)):
            value = provider.render(context)
        else:
            value = provider
        if value is None:
            return Markup("")
        if isinstance(value, Markup):
            return value
        return escape(str(value))

    def slot_providers(self, name: str) -> list[dict[str, Any]]:
        return list(self.slots.get(name, []))

    def render_slot(
        self,
        name: str,
        context: Mapping[str, Any] | None = None,
        *,
        package_keys: set[str] | None = None,
    ) -> Markup:
        rendered = [
            self._render_provider(entry["provider"], dict(context or {}))
            for entry in self.slots.get(name, [])
            if self.is_package_active(entry["package_key"])
            and (package_keys is None or entry["package_key"] in package_keys)
        ]
        return Markup("").join(rendered)

    def render_component(self, name: str, context: Mapping[str, Any] | None = None) -> Markup:
        entry = self.components.get(name)
        if entry is None or not self.is_package_active(entry["package_key"]):
            return Markup("")
        return self._render_provider(entry["provider"], dict(context or {}))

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

    def active_contributions(self, kind: str) -> list[dict[str, Any]]:
        return [
            item
            for item in self.contributions.get(kind, {}).values()
            if self.is_package_active(str(item.get("package_key") or ""))
        ]

    def get_active_contribution(self, kind: str, key: str) -> dict[str, Any] | None:
        item = self.contributions.get(kind, {}).get(key)
        if item is None or not self.is_package_active(str(item.get("package_key") or "")):
            return None
        return item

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
            elif kind == "slots":
                for composite in keys:
                    name, _, key = composite.partition(":")
                    remaining = [
                        item
                        for item in self.slots.get(name, [])
                        if not (item["key"] == key and item["package_key"] == package_key)
                    ]
                    if remaining:
                        self.slots[name] = remaining
                    else:
                        self.slots.pop(name, None)
            elif kind == "template_namespaces":
                keys = set(keys)
                self.template_namespaces = [
                    item
                    for item in self.template_namespaces
                    if not (
                        item["package_key"] == package_key
                        and item["namespace"] in keys
                    )
                ]
            elif kind == "components":
                for key in keys:
                    entry = self.components.get(key)
                    if entry is not None and entry["package_key"] == package_key:
                        self.components.pop(key, None)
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

    def add_slot(self, name: str, provider: Any, *, key: str | None = None) -> None:
        provider_key = key or self._key(provider, "slot")
        self.registry.register_slot(name, provider_key, provider, self.package_key)

    def add_component(self, name: str, provider: Any) -> None:
        self.registry.register_component(name, provider, self.package_key)

    def add_template_namespace(self, namespace: str, directory: Any) -> None:
        self.registry.register_template_namespace(
            namespace, directory, self.package_key
        )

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

    def add_block_type(self, block_type: Any, *, key: str | None = None) -> None:
        self._add("block_types", block_type, key)

    def add_block_container(self, handler: Any, *, key: str | None = None) -> None:
        self._add("block_containers", handler, key)

    def add_uninstall_handler(self, handler: Any, *, key: str | None = None) -> None:
        self._add("uninstall_handlers", handler, key)

    def add_settings_panel(self, panel: Any, *, key: str | None = None) -> None:
        self._add("settings_panels", panel, key)
