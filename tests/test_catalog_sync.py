from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from polyglav_hub import cli
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.catalog import (
    get_module,
    get_package,
    list_app_definitions,
    list_packages,
    replace_dependencies,
)
from polyglav_hub.extensions.sync import sync_catalog


def _manifest(key: str, kind: str, component: str, version: str = "1.0.0", **extra):
    data = {
        "key": key,
        "name": key.title(),
        "version": version,
        "api_version": 1,
        "kernel_version": ">=0.3.0,<0.13.0",
        "entry": "entry.py:register",
        **extra,
    }
    if kind == "module":
        data["modules"] = [
            {"key": component, "name": component.title(), "version": version}
        ]
    else:
        data["apps"] = [
            {
                "key": component,
                "slug": component,
                "name": component.title(),
                "version": version,
                "depends_on": {"blocks": ">=1.0.0,<2.0.0"},
            }
        ]
    return data


def _write(root: Path, name: str, manifest: dict) -> Path:
    package = root / name
    package.mkdir(parents=True, exist_ok=True)
    declared = manifest.get("migrations")
    if isinstance(declared, dict):
        directory = package / "migrations"
        directory.mkdir(exist_ok=True)
        for filename, sql in declared.items():
            (directory / filename).write_text(sql, encoding="utf-8")
        manifest["migrations"] = "migrations"
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return package


def test_sync_catalog_persists_packages_dependencies_and_migrations(
    db: sqlite3.Connection, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    root = tmp_path / "packages"
    blocks = _manifest(
        "blocks",
        "module",
        "blocks",
        migrations={"0001_blocks.sql": "CREATE TABLE blocks_probe (id TEXT PRIMARY KEY);\n"},
    )
    _write(root, "blocks", blocks)
    _write(root, "pages-app", _manifest("pages-app", "app", "pages"))
    result = sync_catalog(db, [str(root)], kernel_version="0.3.0")
    assert result["errors"] == []
    assert result["packages"] == ["blocks", "pages-app"]
    assert result["modules"] == 1
    assert result["app_definitions"] == 1
    assert result["migrations"] == {"blocks": ["0001_blocks"]}
    assert get_package(db, "blocks")["source"] == "local"
    assert get_module(db, "blocks")["version"] == "1.0.0"
    assert list_app_definitions(db)[0]["depends_on"] == {"blocks": ">=1.0.0,<2.0.0"}
    assert db.execute("SELECT name FROM sqlite_master WHERE name = 'blocks_probe'").fetchone()
    again = sync_catalog(db, [str(root)], kernel_version="0.3.0")
    assert again["errors"] == []
    assert again["migrations"] == {}
    with transaction(db):
        db.execute("UPDATE packages SET enabled = 0 WHERE key = 'blocks'")
        db.execute("UPDATE modules SET enabled = 0 WHERE key = 'blocks'")
    sync_catalog(db, [str(root)], kernel_version="0.3.0")
    assert get_package(db, "blocks")["enabled"] is False
    assert get_module(db, "blocks")["enabled"] is False


def test_sync_blocks_incompatible_module_update(
    db: sqlite3.Connection, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    root = tmp_path / "packages"
    _write(root, "blocks", _manifest("blocks", "module", "blocks"))
    sync_catalog(db, [str(root)], kernel_version="0.3.0")
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        app = install_app(
            db,
            owner["id"],
            {"key": "pages", "name": "Pages", "slug": "pages", "join_policy": "invite_only"},
        )
        replace_dependencies(db, "app", app["id"], {"blocks": ">=1.0.0,<1.5.0"})
    updated = _manifest(
        "blocks",
        "module",
        "blocks",
        version="2.0.0",
        migrations={"0002_v2.sql": "CREATE TABLE blocks_v2_probe (id TEXT PRIMARY KEY);\n"},
    )
    _write(root, "blocks", updated)
    result = sync_catalog(db, [str(root)], kernel_version="0.3.0")
    assert result["packages"] == []
    codes = [item["code"] for item in result["errors"]]
    assert codes == ["update_blocked"]
    assert result["errors"][0]["owner_key"] == app["id"]
    assert result["errors"][0]["package_key"] == "blocks"
    assert result["errors"][0]["constraint"] == ">=1.0.0,<1.5.0"
    assert get_module(db, "blocks")["version"] == "1.0.0"
    assert get_package(db, "blocks")["version"] == "1.0.0"
    assert not db.execute(
        "SELECT name FROM sqlite_master WHERE name = 'blocks_v2_probe'"
    ).fetchone()


def test_sync_reports_migration_failure_without_catalog_write(
    db: sqlite3.Connection, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    root = tmp_path / "packages"
    _write(
        root,
        "broken",
        _manifest(
            "broken",
            "module",
            "broken",
            migrations={"0001_bad.sql": "CREATE TABLE broken_probe (id TEXT);\nINSERT INTO missing VALUES (1);\n"},
        ),
    )
    result = sync_catalog(db, [str(root)], kernel_version="0.3.0")
    assert result["packages"] == []
    assert result["errors"][0]["code"] == "migration_error"
    assert list_packages(db) == []


def test_packages_sync_cli(
    tmp_path: Path, monkeypatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    packages = tmp_path / "packages"
    _write(packages, "blocks", _manifest("blocks", "module", "blocks"))
    config = tmp_path / "config.toml"
    config.write_text(
        f'data_dir = "{tmp_path / "data"}"\npackages_dirs = ["{packages}"]\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("POLYGLAV_HUB_CONFIG", str(config))
    assert cli.main(["packages", "sync"]) == 0
    output = capsys.readouterr().out
    assert "Synced 1 package(s)" in output
    assert "blocks" in output
    # Re-running is idempotent.
    assert cli.main(["packages", "sync"]) == 0
    assert "Synced 1 package(s)" in capsys.readouterr().out
