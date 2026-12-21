from __future__ import annotations

import sqlite3

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions.catalog import (
    replace_dependencies,
    upsert_app_definition,
    upsert_module,
    upsert_package,
)
from polyglav_hub.extensions.dependencies import (
    active_dependents,
    app_declares_module,
    app_definition_installable,
    catalog_definitions,
    definition_diagnostics,
    reverse_dependents,
    update_diagnostics,
)
from polyglav_hub.extensions.manifest import validate_package_manifest


def store_package(db: sqlite3.Connection, *, module=None, app=None, key=None, version="1.0.0"):
    if module:
        manifest = validate_package_manifest(
            {
                "key": key or f"{module}-pkg",
                "name": module.title(),
                "version": version,
                "api_version": 1,
                "kernel_version": ">=0.3.0,<0.13.0",
                "entry": "entry.py:register",
                "modules": [
                    {
                        "key": module,
                        "name": module.title(),
                        "version": version,
                        "depends_on": {},
                    }
                ],
            }
        )
        with transaction(db):
            upsert_package(db, manifest, f"/tmp/{manifest['key']}/manifest.json")
            upsert_module(db, manifest["modules"][0])
        return manifest
    manifest = validate_package_manifest(
        {
            "key": key or f"{app}-app",
            "name": app.title(),
            "version": version,
            "api_version": 1,
            "kernel_version": ">=0.3.0,<0.13.0",
            "entry": "entry.py:register",
            "apps": [
                {
                    "key": app,
                    "name": app.title(),
                    "slug": app,
                    "version": version,
                    "depends_on": {"blocks": ">=1.0.0,<2.0.0"},
                    "join_policy": "open",
                }
            ],
        }
    )
    with transaction(db):
        upsert_package(db, manifest, f"/tmp/{manifest['key']}/manifest.json")
        upsert_app_definition(db, manifest["apps"][0])
    return manifest


def test_definition_diagnostics_and_installability(db: sqlite3.Connection) -> None:
    store_package(db, app="pages")
    diagnostics = definition_diagnostics(db, "pages")
    assert diagnostics[0]["code"] == "module_missing"
    assert diagnostics[0]["module_key"] == "blocks"
    assert diagnostics[0]["constraint"] == ">=1.0.0,<2.0.0"
    assert not app_definition_installable(db, "pages")[0]
    store_package(db, module="blocks")
    assert definition_diagnostics(db, "pages") == []
    catalog = catalog_definitions(db)
    assert catalog[0]["key"] == "pages"
    assert catalog[0]["installable"] is True
    assert catalog[0]["installed"] is False
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 0 WHERE key = 'blocks-pkg'")
    assert [item["code"] for item in definition_diagnostics(db, "pages")] == ["module_disabled"]
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 1 WHERE key = 'blocks-pkg'")
        db.execute("UPDATE modules SET enabled = 0 WHERE key = 'blocks'")
    assert [item["code"] for item in definition_diagnostics(db, "pages")] == ["module_disabled"]
    with transaction(db):
        db.execute("UPDATE modules SET enabled = 1 WHERE key = 'blocks'")
        db.execute("UPDATE modules SET version = '2.0.0' WHERE key = 'blocks'")
    assert [item["code"] for item in definition_diagnostics(db, "pages")] == ["module_incompatible"]
    assert definition_diagnostics(db, "missing")[0]["code"] == "definition_missing"


def test_recursive_dependencies_and_disabled_package(db: sqlite3.Connection) -> None:
    store_package(db, module="base")
    store_package(db, module="blocks", key="blocks-pkg")
    with transaction(db):
        replace_dependencies(db, "module", "blocks", {"base": ">=1.0.0,<2.0.0"})
        db.execute("UPDATE packages SET enabled = 0 WHERE key = 'base-pkg'")
    with transaction(db):
        db.execute(
            "UPDATE extension_dependencies SET version_constraint = '>=1.0.0,<2.0.0' WHERE owner_kind = 'module' AND owner_key = 'blocks'"
        )
    store_package(db, app="pages")
    errors = definition_diagnostics(db, "pages")
    assert errors[0]["code"] == "module_disabled"
    assert errors[0]["module_key"] == "base"


def test_reverse_dependents_and_update_diagnostics(db: sqlite3.Connection) -> None:
    store_package(db, module="blocks")
    store_package(db, app="pages")
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        app = install_app(
            db,
            owner["id"],
            {
                "key": "pages",
                "name": "Pages",
                "slug": "pages",
                "join_policy": "open",
            },
        )
        replace_dependencies(db, "app", app["id"], {"blocks": ">=1.0.0,<1.5.0"})
    dependents = reverse_dependents(db, "blocks")
    assert sorted((item["owner_kind"], item["owner_key"]) for item in dependents) == sorted([
        ("app_definition", "pages"),
        ("app", app["id"]),
    ])
    assert all(item["satisfied"] for item in dependents)
    blocked = update_diagnostics(db, {"blocks": "2.0.0"})
    assert {item["owner_kind"] for item in blocked} == {"app", "app_definition"}
    assert all(item["code"] == "update_blocked" for item in blocked)
    assert update_diagnostics(db, {"blocks": "1.4.0"}) == []
    catalog = catalog_definitions(db)
    assert catalog[0]["installed"] is True
    assert catalog[0]["installed_app_id"] == app["id"]
    assert catalog[0]["installable"] is False
    assert [item["owner_kind"] for item in active_dependents(db, "blocks")] == ["app"]


def test_active_dependents_ignores_disabled_modules(db: sqlite3.Connection) -> None:
    store_package(db, module="base")
    store_package(db, module="blocks")
    with transaction(db):
        replace_dependencies(db, "module", "blocks", {"base": ">=1.0.0,<2.0.0"})
    assert [item["owner_key"] for item in active_dependents(db, "base")] == ["blocks"]
    assert active_dependents(db, "base", exclude_owner=("module", "blocks")) == []
    with transaction(db):
        db.execute("UPDATE modules SET enabled = 0 WHERE key = 'blocks'")
    assert active_dependents(db, "base") == []


def test_transitive_module_dependencies_authorize_module_apis(db: sqlite3.Connection) -> None:
    store_package(db, module="blocks")
    store_package(db, module="pages")
    with transaction(db):
        replace_dependencies(db, "module", "pages", {"blocks": ">=1.0.0,<2.0.0"})
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        app = install_app(
            db,
            owner["id"],
            {
                "key": "pages",
                "name": "Pages",
                "slug": "pages",
                "join_policy": "open",
                "depends_on": {"pages": ">=1.0.0,<2.0.0"},
            },
        )
    assert app_declares_module(db, app["id"], "pages")
    assert app_declares_module(db, app["id"], "blocks")
    assert not app_declares_module(db, app["id"], "missing")
