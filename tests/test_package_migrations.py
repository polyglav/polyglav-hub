from __future__ import annotations

from pathlib import Path

import pytest

from polyglav_hub.migrations import (
    MigrationChecksumError,
    MigrationError,
    apply_package_migrations,
    package_migration_status,
)


def test_package_migrations_namespaced_and_idempotent(db, tmp_path: Path) -> None:
    root = tmp_path / "migrations"
    root.mkdir()
    (root / "0001_sample.sql").write_text(
        "CREATE TABLE IF NOT EXISTS sample_notes (id TEXT PRIMARY KEY);\n", encoding="utf-8"
    )
    assert apply_package_migrations(db, "module:blocks", root) == ["0001_sample"]
    assert apply_package_migrations(db, "module:blocks", root) == []
    status = package_migration_status(db, "module:blocks", root)
    assert status.applied == ("0001_sample",)
    assert status.ready
    assert apply_package_migrations(db, "app:pages", root) == ["0001_sample"]
    assert package_migration_status(db, "app:pages", root).applied == ("0001_sample",)
    assert apply_package_migrations(db, "module:blocks", None) == []
    assert apply_package_migrations(db, "module:blocks", "") == []
    rows = db.execute(
        "SELECT owner_key, version FROM package_migrations ORDER BY owner_key, version"
    ).fetchall()
    assert [(row["owner_key"], row["version"]) for row in rows] == [
        ("app:pages", "0001_sample"),
        ("module:blocks", "0001_sample"),
    ]


def test_package_migration_checksum_rollback_and_namespace_validation(
    db, tmp_path: Path
) -> None:
    root = tmp_path / "migrations"
    root.mkdir()
    path = root / "0001_sample.sql"
    path.write_text(
        "CREATE TABLE IF NOT EXISTS sample_notes (id TEXT PRIMARY KEY);\n", encoding="utf-8"
    )
    apply_package_migrations(db, "module:blocks", root)
    path.write_text(
        "CREATE TABLE IF NOT EXISTS sample_notes (id TEXT PRIMARY KEY);\n-- changed\n",
        encoding="utf-8",
    )
    with pytest.raises(MigrationChecksumError):
        apply_package_migrations(db, "module:blocks", root)
    assert package_migration_status(db, "module:blocks", root).mismatches == ("0001_sample",)
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "0001_bad.sql").write_text(
        "CREATE TABLE sample_broken (id TEXT);\nINSERT INTO missing VALUES (1);\n",
        encoding="utf-8",
    )
    with pytest.raises(Exception):
        apply_package_migrations(db, "app:pages", bad)
    table = db.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sample_broken'"
    ).fetchone()
    assert table is None
    with pytest.raises(MigrationError):
        apply_package_migrations(db, "missing", tmp_path / "missing")
    for owner in ("blocks", "package:", "other:blocks", "package:Bad"):
        with pytest.raises(MigrationError):
            apply_package_migrations(db, owner, root)
