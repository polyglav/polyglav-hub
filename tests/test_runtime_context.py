from __future__ import annotations

from pathlib import Path

import pytest
from flask import Blueprint, Flask

from polyglav_hub.db import transaction
from polyglav_hub.extensions.catalog import upsert_package
from polyglav_hub.extensions.context import ExtensionContext, ExtensionRegistry
from polyglav_hub.extensions.manifest import ManifestError, validate_package_manifest
from polyglav_hub.extensions.runtime import load_extensions, load_package_entry


def test_context_registration_and_cleanup() -> None:
    registry = ExtensionRegistry()
    context = ExtensionContext(registry, "alpha")
    blueprint = Blueprint("alpha_views", __name__)
    context.add_blueprint(blueprint, prefix="/alpha")
    context.add_template_globals({"alpha_value": "one"})
    context.add_template_filter("alpha_upper", str.upper)
    context.add_comment_target({"key": "alpha.comments"})
    context.add_search_indexer({"key": "alpha.search"})
    context.add_revision_handler({"key": "alpha.revisions"})
    context.add_trash_handler({"key": "alpha.trash"})
    context.add_export_handler({"key": "alpha.export"})
    context.add_notification_channel({"key": "alpha.inapp"})
    context.add_tool({"key": "alpha.tool"})
    context.add_widget({"key": "alpha.widget"})
    context.add_settings_panel({"key": "alpha.settings"})
    assert registry.blueprints[0]["package_key"] == "alpha"
    assert registry.blueprint_packages["alpha_views"] == "alpha"
    assert registry.template_globals["alpha_value"] == "one"
    assert registry.template_filters["alpha_upper"]("x") == "X"
    for kind in (
        "comment_targets",
        "search_indexers",
        "revision_handlers",
        "trash_handlers",
        "export_handlers",
        "notification_channels",
        "tools",
        "widgets",
        "settings_panels",
    ):
        assert registry.list_contributions(kind)[0]["package_key"] == "alpha"
    context2 = ExtensionContext(registry, "beta")
    context2.add_tool({"key": "beta.tool"})
    registry.clear_package("alpha")
    assert [item["key"] for item in registry.list_contributions("tools")] == ["beta.tool"]
    assert registry.blueprints == []
    assert "alpha_value" not in registry.template_globals
    assert "alpha_upper" not in registry.template_filters
    registry.clear_package("beta")
    assert registry.list_contributions("tools") == []


def test_duplicate_registration_rejected() -> None:
    registry = ExtensionRegistry()
    first = ExtensionContext(registry, "alpha")
    second = ExtensionContext(registry, "beta")
    first.add_tool({"key": "shared"})
    with pytest.raises(ManifestError):
        second.add_tool({"key": "shared"})
    with pytest.raises(ManifestError):
        first.add_blueprint(Blueprint("dup", __name__))
        first.add_blueprint(Blueprint("dup", __name__))
    first.add_template_globals({"shared": 1})
    with pytest.raises(ManifestError):
        second.add_template_globals({"shared": 2})
    with pytest.raises(ManifestError):
        second.add_tool({"name": ""})
    with pytest.raises(ManifestError):
        second._add("unknown_kind", {"key": "x"})


def test_load_package_entry_and_cleanup_on_failure(tmp_path: Path) -> None:
    package = tmp_path / "sample"
    package.mkdir()
    (package / "entry.py").write_text(
        "def register(context):\n"
        "    context.add_tool({'key': 'sample.tool'})\n"
        "    context.add_template_filter('sample_upper', str.upper)\n",
        encoding="utf-8",
    )
    record = {
        "key": "sample",
        "entry": "entry.py:register",
        "manifest_path": str(package / "manifest.json"),
    }
    registry = ExtensionRegistry()
    context = load_package_entry(registry, record)
    assert context.package_key == "sample"
    assert registry.get_contribution("tools", "sample.tool")["package_key"] == "sample"
    assert registry.template_filters["sample_upper"]("a") == "A"
    load_package_entry(registry, record)
    assert len(registry.list_contributions("tools")) == 1

    broken = tmp_path / "broken"
    broken.mkdir()
    (broken / "entry.py").write_text(
        "def register(context):\n"
        "    context.add_tool({'key': 'broken.tool'})\n"
        "    raise RuntimeError('registration failed')\n",
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError):
        load_package_entry(
            registry,
            {
                "key": "broken-pkg",
                "entry": "entry.py:register",
                "manifest_path": str(broken / "manifest.json"),
            },
        )
    assert registry.get_contribution("tools", "broken.tool") is None
    assert "broken-pkg" not in registry.loaded_entries


def test_load_extensions_applies_enabled_packages_and_skips_disabled(
    app: Flask, db
) -> None:
    good = validate_package_manifest(
        {
            "key": "sample",
            "name": "Sample",
            "version": "1.0.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.11.0",
            "entry": "entry.py:register",
            "modules": [{"key": "sample", "name": "Sample", "version": "1.0.0"}],
        }
    )
    directory = Path(app.config["DATA_DIR"]) / "sample"
    directory.mkdir()
    (directory / "entry.py").write_text(
        "def register(context):\n    context.add_tool({'key': 'sample.runtime'})\n",
        encoding="utf-8",
    )
    with transaction(db):
        upsert_package(db, good, str(directory / "manifest.json"))
    with app.app_context():
        load_extensions(app)
    registry: ExtensionRegistry = app.extensions["extensions"]
    assert registry.get_contribution("tools", "sample.runtime") is not None
    assert registry.errors == []
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 0 WHERE key = 'sample'")
    with app.app_context():
        load_extensions(app)
    assert registry.get_contribution("tools", "sample.runtime") is None


def test_slot_and_component_registries_escape_and_cleanup() -> None:
    from markupsafe import Markup

    registry = ExtensionRegistry()
    first = ExtensionContext(registry, "alpha")
    first.add_slot("app_nav", lambda context: Markup("<span>Alpha</span>"), key="alpha.nav")
    first.add_component(
        "block_editor",
        lambda context: Markup(f"<div>{context['title']}</div>"),
    )
    second = ExtensionContext(registry, "beta")
    second.add_slot(
        "app_nav",
        lambda context: f"<b>{context['label']}</b>",
        key="beta.nav",
    )
    providers = registry.slot_providers("app_nav")
    assert [item["key"] for item in providers] == ["alpha.nav", "beta.nav"]
    rendered = registry.render_slot("app_nav", {"label": "<unsafe>"})
    assert rendered == Markup("<span>Alpha</span>&lt;b&gt;&lt;unsafe&gt;&lt;/b&gt;")
    assert registry.render_slot(
        "app_nav", {"label": "<unsafe>"}, package_keys={"beta"}
    ) == Markup("&lt;b&gt;&lt;unsafe&gt;&lt;/b&gt;")
    assert registry.render_slot("app_nav", {"label": "x"}, package_keys=set()) == Markup("")
    assert registry.render_component("block_editor", {"title": "Page"}) == Markup(
        "<div>Page</div>"
    )
    assert registry.render_component("missing") == Markup("")
    with pytest.raises(ManifestError):
        first.add_slot("app_nav", {"key": "alpha.nav"})
    with pytest.raises(ManifestError):
        second.add_component("block_editor", "other")
    assert "block_editor" in registry.components
    registry.clear_package("alpha")
    assert [item["key"] for item in registry.slot_providers("app_nav")] == ["beta.nav"]
    assert "block_editor" not in registry.components
    registry.clear_package("beta")
    assert registry.slot_providers("app_nav") == []
