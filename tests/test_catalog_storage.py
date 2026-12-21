from __future__ import annotations

import sqlite3

import pytest

from polyglav_hub.db import transaction
from polyglav_hub.extensions.catalog import (
    dependency_map,
    get_app_definition,
    get_app_definition_by_slug,
    get_module,
    get_package,
    list_app_definitions,
    list_dependencies,
    list_modules,
    list_packages,
    replace_dependencies,
    upsert_app_definition,
    upsert_module,
    upsert_package,
)
from polyglav_hub.extensions.manifest import validate_package_manifest


def seed_packages(db: sqlite3.Connection) -> tuple[dict, dict]:
    module_package = validate_package_manifest(
        {
            "key": "blocks",
            "name": "Blocks",
            "version": "1.2.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.13.0",
            "entry": "entry.py:register",
            "modules": [
                {
                    "key": "blocks",
                    "name": "Blocks",
                    "version": "1.2.0",
                    "depends_on": {},
                }
            ],
        },
        source="local",
    )
    app_package = validate_package_manifest(
        {
            "key": "pages-app",
            "name": "Pages App",
            "version": "2.1.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.13.0",
            "entry": "entry.py:register",
            "apps": [
                {
                    "key": "pages",
                    "name": "Pages",
                    "slug": "pages",
                    "version": "2.1.0",
                    "join_policy": "open",
                    "depends_on": {"blocks": ">=1.0.0,<2.0.0"},
                    "settings": {"show_backlinks": {"type": "boolean", "default": True}},
                }
            ],
        },
        source="distribution",
    )
    with transaction(db):
        upsert_package(db, module_package, "/tmp/blocks/manifest.json")
        upsert_module(db, module_package["modules"][0])
        upsert_package(db, app_package, "/tmp/pages/manifest.json")
        upsert_app_definition(db, app_package["apps"][0])
    return module_package, app_package


def test_catalog_storage_and_dependency_edges(db: sqlite3.Connection) -> None:
    module_package, app_package = seed_packages(db)
    package = get_package(db, "blocks")
    assert package is not None
    assert package["source"] == "local"
    assert package["migrations_path"] == ""
    assert [item["key"] for item in list_packages(db)] == ["blocks", "pages-app"]
    module = get_module(db, "blocks")
    assert module is not None
    assert module["version"] == "1.2.0"
    assert module["manifest"]["key"] == "blocks"
    definition = get_app_definition(db, "pages")
    assert definition is not None
    assert definition["package_key"] == "pages-app"
    assert definition["slug"] == "pages"
    assert definition["join_policy"] == "open"
    assert definition["settings"]["show_backlinks"]["default"] is True
    assert get_app_definition_by_slug(db, "pages")["key"] == "pages"
    assert [item["key"] for item in list_modules(db)] == ["blocks"]
    assert [item["key"] for item in list_app_definitions(db)] == ["pages"]
    assert dependency_map(db, "app_definition", "pages") == {"blocks": ">=1.0.0,<2.0.0"}
    edges = list_dependencies(db, dependency_key="blocks")
    assert [(item["owner_kind"], item["owner_key"]) for item in edges] == [
        ("app_definition", "pages")
    ]
    with transaction(db):
        replace_dependencies(db, "app", "app-1", {"blocks": ">=1.0.0,<2.0.0"})
        replace_dependencies(db, "app", "app-1", {"blocks": ">=1.0.0,<1.2.0"})
    assert dependency_map(db, "app", "app-1") == {"blocks": ">=1.0.0,<1.2.0"}
    assert app_package["apps"][0]["key"] == "pages"


def test_upserts_preserve_lifecycle_state(db: sqlite3.Connection) -> None:
    seed_packages(db)
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 0 WHERE key = 'blocks'")
        db.execute("UPDATE modules SET enabled = 0 WHERE key = 'blocks'")
        upsert_package(db, validate_package_manifest({
            "key": "blocks",
            "name": "Blocks",
            "version": "1.3.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.13.0",
            "entry": "entry.py:register",
            "modules": [{"key": "blocks", "name": "Blocks", "version": "1.3.0"}],
        }), "/tmp/blocks/manifest.json")
        module = validate_package_manifest({
            "key": "blocks",
            "name": "Blocks",
            "version": "1.3.0",
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.13.0",
            "entry": "entry.py:register",
            "modules": [{"key": "blocks", "name": "Blocks", "version": "1.3.0"}],
        })["modules"][0]
        upsert_module(db, module)
    assert get_package(db, "blocks")["enabled"] is False
    assert get_package(db, "blocks")["version"] == "1.3.0"
    assert get_module(db, "blocks")["enabled"] is False
    assert get_module(db, "blocks")["version"] == "1.3.0"


def test_schema_constraints(db: sqlite3.Connection) -> None:
    seed_packages(db)
    with pytest.raises(sqlite3.IntegrityError):
        with transaction(db):
            db.execute(
                "INSERT INTO extension_dependencies (owner_kind, owner_key, dependency_key, version_constraint, updated_at) VALUES ('bad', 'x', 'y', '*', 'now')"
            )
    with pytest.raises(sqlite3.IntegrityError):
        with transaction(db):
            db.execute(
                "INSERT INTO app_definitions (key, package_key, name, slug, version, manifest_json, discovered_at, updated_at) VALUES ('other', 'pages-app', 'Other', 'pages', '1.0.0', '{}', 'now', 'now')"
            )
