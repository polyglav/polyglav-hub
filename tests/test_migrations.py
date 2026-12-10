from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from polyglav_hub.db import connect
from polyglav_hub.migrations import (
    MigrationChecksumError,
    MigrationError,
    apply_migrations,
    discover_migrations,
    migration_status,
    split_sql,
)


def _write_migrations(root: Path) -> None:
    (root / "0001_create.sql").write_text(
        "CREATE TABLE items (id TEXT PRIMARY KEY);\n",
        encoding="utf-8",
    )


def test_discover_migrations(tmp_path: Path) -> None:
    root = tmp_path / "migrations"
    root.mkdir()
    _write_migrations(root)
    migrations = discover_migrations(root)
    assert [migration.version for migration in migrations] == ["0001_create"]
    assert len(migrations[0].checksum) == 64


def test_apply_and_status(tmp_path: Path) -> None:
    root = tmp_path / "migrations"
    root.mkdir()
    _write_migrations(root)
    connection = connect(tmp_path / "hub.sqlite3")
    try:
        applied = apply_migrations(connection, root)
        assert applied == ["0001_create"]
        assert connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0
        status = migration_status(connection, root)
        assert status.ready
        assert status.applied == ("0001_create",)
        assert status.pending == ()
    finally:
        connection.close()


def test_apply_is_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "migrations"
    root.mkdir()
    _write_migrations(root)
    connection = connect(tmp_path / "hub.sqlite3")
    try:
        assert apply_migrations(connection, root) == ["0001_create"]
        assert apply_migrations(connection, root) == []
    finally:
        connection.close()


def test_checksum_mismatch(tmp_path: Path) -> None:
    root = tmp_path / "migrations"
    root.mkdir()
    _write_migrations(root)
    connection = connect(tmp_path / "hub.sqlite3")
    try:
        apply_migrations(connection, root)
        with (root / "0001_create.sql").open("a", encoding="utf-8") as handle:
            handle.write("-- changed\n")
        with pytest.raises(MigrationChecksumError):
            apply_migrations(connection, root)
        status = migration_status(connection, root)
        assert status.mismatches == ("0001_create",)
    finally:
        connection.close()


def test_failed_migration_rolls_back(tmp_path: Path) -> None:
    root = tmp_path / "migrations"
    root.mkdir()
    _write_migrations(root)
    (root / "0002_bad.sql").write_text(
        "CREATE TABLE broken (id TEXT);\nINSERT INTO missing VALUES (1);\n",
        encoding="utf-8",
    )
    connection = connect(tmp_path / "hub.sqlite3")
    try:
        with pytest.raises(sqlite3.OperationalError):
            apply_migrations(connection, root)
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'broken'"
        ).fetchone()
        assert table is None
    finally:
        connection.close()


def test_pending_status(tmp_path: Path) -> None:
    root = tmp_path / "migrations"
    root.mkdir()
    _write_migrations(root)
    connection = connect(tmp_path / "hub.sqlite3")
    try:
        status = migration_status(connection, root)
        assert status.pending == ("0001_create",)
        assert not status.ready
    finally:
        connection.close()


def test_split_sql() -> None:
    statements = split_sql("CREATE TABLE a (id TEXT);\n\nCREATE TABLE b (id TEXT);\n")
    assert len(statements) == 2


def test_incomplete_sql() -> None:
    with pytest.raises(MigrationError):
        split_sql("CREATE TABLE a (id TEXT)")


def test_kernel_migrations_apply(tmp_path: Path) -> None:
    connection = connect(tmp_path / "hub.sqlite3")
    try:
        applied = apply_migrations(connection)
        assert "0001_system_metadata" in applied
        assert migration_status(connection).ready
    finally:
        connection.close()
