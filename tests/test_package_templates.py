from __future__ import annotations

from pathlib import Path

import pytest
from jinja2 import TemplateNotFound

from polyglav_hub.extensions.context import ExtensionRegistry


def test_package_template_namespaces_are_isolated_and_active(tmp_path: Path) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    (first / "card.html").write_text("<p>first</p>", encoding="utf-8")
    (second / "card.html").write_text("<p>second</p>", encoding="utf-8")
    registry = ExtensionRegistry()
    registry.register_template_namespace("one", first, "one")
    registry.register_template_namespace("two", second, "two")
    assert registry.active_template_namespaces()[0]["namespace"] == "one"
    with pytest.raises(Exception):
        registry.register_template_namespace("one", first, "three")
    registry.set_active_checker(lambda key: key != "one")
    assert [item["namespace"] for item in registry.active_template_namespaces()] == ["two"]
    registry.clear_package("two")
    assert registry.active_template_namespaces() == []


def test_package_template_loader_rejects_missing_and_unsafe_paths(tmp_path: Path) -> None:
    from jinja2 import Environment

    from polyglav_hub.extensions.templates import PackageTemplateLoader

    root = tmp_path / "templates"
    root.mkdir()
    (root / "hello.html").write_text("Hello {{ name }}", encoding="utf-8")
    registry = ExtensionRegistry()
    registry.register_template_namespace("pkg", root, "pkg")
    env = Environment(
        loader=PackageTemplateLoader(registry),
        autoescape=True,
        cache_size=0,
    )
    assert env.get_template("pkg/hello.html").render(name="<x>") == "Hello &lt;x&gt;"
    with pytest.raises(TemplateNotFound):
        env.get_template("pkg/../hello.html")
    registry.set_active_checker(lambda key: False)
    with pytest.raises(TemplateNotFound):
        env.get_template("pkg/hello.html")
