from __future__ import annotations

import json
from pathlib import Path

import pytest

from polyglav_hub.extensions.manifest import (
    ManifestError,
    load_package_manifest,
    parse_version,
    satisfies,
    validate_app_definition,
    validate_module,
    validate_package_manifest,
)


def module_manifest(**overrides):
    data = {
        "key": "blocks",
        "name": "Blocks",
        "version": "1.2.0",
        "api_version": 1,
        "kernel_version": ">=0.3.0,<0.13.0",
        "description": "Shared block content and editor primitives",
        "entry": "entry.py:register",
        "modules": [
            {
                "key": "blocks",
                "name": "Blocks",
                "version": "1.2.0",
                "capabilities": ["block-editor"],
                "depends_on": {},
            }
        ],
    }
    data.update(overrides)
    return data


def app_manifest(**overrides):
    data = {
        "key": "pages-app",
        "name": "Pages App",
        "version": "2.0.0",
        "api_version": 1,
        "kernel_version": ">=0.3.0,<0.13.0",
        "icon": "note",
        "entry": "entry.py:register",
        "apps": [
            {
                "key": "pages",
                "name": "Pages",
                "version": "2.0.0",
                "description": "Nested pages",
                "icon": "note",
                "join_policy": "open",
                "depends_on": {"blocks": ">=1.0.0,<2.0.0"},
                "permissions": ["pages.read"],
                "settings": {
                    "show_backlinks": {
                        "type": "boolean",
                        "default": True,
                        "label": "Show backlinks",
                    }
                },
                "nav": [{"key": "tree", "label": "Pages", "route": "/pages", "icon": "note"}],
            }
        ],
    }
    data.update(overrides)
    return data


def test_versions_and_constraints() -> None:
    assert parse_version("1.2.3") == (1, 2, 3)
    assert parse_version("1.2.3-beta.1+build") == (1, 2, 3)
    assert satisfies("1.4.0", ">=1.2.0,<2.0.0")
    assert not satisfies("2.0.0", ">=1.2.0,<2.0.0")
    assert satisfies("1.2.0", "=1.2.0")
    assert satisfies("1.2.4", "*")
    for invalid in ("", "1.2", "v1.2.3", "x.y.z"):
        with pytest.raises(ManifestError):
            parse_version(invalid)
    for invalid in ("^1.2.0", "1.2.0"):
        with pytest.raises(ManifestError):
            satisfies("1.2.0", invalid)


def test_valid_separate_module_and_app_packages() -> None:
    module_package = validate_package_manifest(module_manifest(), source="local")
    assert module_package["key"] == "blocks"
    assert module_package["source"] == "local"
    assert module_package["modules"][0]["version"] == "1.2.0"
    assert module_package["apps"] == []

    app_package = validate_package_manifest(app_manifest())
    definition = app_package["apps"][0]
    assert definition["slug"] == "pages"
    assert definition["version"] == "2.0.0"
    assert definition["depends_on"] == {"blocks": ">=1.0.0,<2.0.0"}
    assert definition["join_policy"] == "open"
    assert definition["settings"]["show_backlinks"]["default"] is True
    assert definition["nav"][0]["route"] == "/pages"


def test_package_must_be_strictly_one_component() -> None:
    both = module_manifest()
    both["apps"] = app_manifest()["apps"]
    with pytest.raises(ManifestError, match="exactly one"):
        validate_package_manifest(both)
    with pytest.raises(ManifestError, match="exactly one"):
        validate_package_manifest(module_manifest(modules=[], apps=[]))
    two_modules = module_manifest(
        modules=[
            module_manifest()["modules"][0],
            {**module_manifest()["modules"][0], "key": "pages"},
        ]
    )
    with pytest.raises(ManifestError, match="exactly one"):
        validate_package_manifest(two_modules)


@pytest.mark.parametrize(
    "overrides",
    [
        {"key": "Bad Key"},
        {"name": ""},
        {"version": "1.0"},
        {"api_version": 2},
        {"api_version": True},
        {"kernel_version": "not a constraint"},
        {"entry": "missing-function"},
        {"migrations": "../outside"},
        {"migrations": "/absolute"},
    ],
)
def test_package_validation_rejects_invalid_fields(overrides) -> None:
    with pytest.raises(ManifestError):
        validate_package_manifest(module_manifest(**overrides))


def test_module_and_app_field_validation() -> None:
    with pytest.raises(ManifestError):
        validate_module({"key": "blocks", "name": "Blocks"}, package_key="blocks")
    with pytest.raises(ManifestError):
        validate_module(
            {
                "key": "blocks",
                "name": "Blocks",
                "version": "1.0.0",
                "depends_on": {"pages": ">=bad"},
            },
            package_key="blocks",
        )
    with pytest.raises(ManifestError):
        validate_module(
            {"key": "blocks", "name": "Blocks", "version": "1.0.0", "capabilities": "x"},
            package_key="blocks",
        )
    with pytest.raises(ManifestError):
        validate_app_definition(
            {
                "key": "pages",
                "name": "Pages",
                "version": "1.0.0",
                "settings": {"x": {"type": "boolean", "default": "yes"}},
            },
            package_key="pages-app",
        )
    with pytest.raises(ManifestError):
        validate_app_definition(
            {
                "key": "pages",
                "name": "Pages",
                "version": "1.0.0",
                "settings": {"Bad Key": {"type": "string"}},
            },
            package_key="pages-app",
        )
    with pytest.raises(ManifestError):
        validate_app_definition(
            {
                "key": "pages",
                "name": "Pages",
                "version": "1.0.0",
                "nav": [
                    {"key": "tree", "label": "Pages"},
                    {"key": "tree", "label": "Again"},
                ],
            },
            package_key="pages-app",
        )


def test_load_manifest_file(tmp_path: Path) -> None:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(module_manifest()), encoding="utf-8")
    loaded = load_package_manifest(path)
    assert loaded["key"] == "blocks"
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    with pytest.raises(ManifestError):
        load_package_manifest(broken)
