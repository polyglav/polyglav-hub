from __future__ import annotations

import hashlib
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .db import transaction

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class MigrationError(Exception):
    pass


class MigrationChecksumError(MigrationError):
    pass


@dataclass(frozen=True)
class Migration:
    version: str
    path: Path
    checksum: str


@dataclass(frozen=True)
class MigrationStatus:
    applied: tuple[str, ...]
    pending: tuple[str, ...]
    mismatches: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return not self.pending and not self.mismatches


def _checksum(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def discover_migrations(directory: str | Path | None = None) -> list[Migration]:
    root = Path(directory) if directory is not None else MIGRATIONS_DIR
    if not root.exists():
        raise MigrationError(f"Migrations directory not found: {root}")
    migrations = [
        Migration(version=path.stem, path=path, checksum=_checksum(path))
        for path in sorted(root.glob("*.sql"))
    ]
    versions = [migration.version for migration in migrations]
    if len(versions) != len(set(versions)):
        raise MigrationError("Duplicate migration versions")
    return migrations


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def ensure_schema_migrations(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            version TEXT PRIMARY KEY,
            checksum TEXT NOT NULL,
            applied_at TEXT NOT NULL,
            execution_ms INTEGER NOT NULL
        )
        """
    )


def applied_migrations(connection: sqlite3.Connection) -> dict[str, str]:
    if not _table_exists(connection, "schema_migrations"):
        return {}
    rows = connection.execute(
        "SELECT version, checksum FROM schema_migrations ORDER BY version"
    ).fetchall()
    return {str(row["version"]): str(row["checksum"]) for row in rows}


def split_sql(script: str) -> list[str]:
    statements: list[str] = []
    buffer = ""
    for line in script.splitlines(keepends=True):
        buffer += line
        if sqlite3.complete_statement(buffer):
            statement = buffer.strip()
            if statement:
                statements.append(statement)
            buffer = ""
    if buffer.strip():
        raise MigrationError("Incomplete SQL statement")
    return statements


def apply_migrations(
    connection: sqlite3.Connection,
    directory: str | Path | None = None,
) -> list[str]:
    migrations = discover_migrations(directory)
    ensure_schema_migrations(connection)
    applied = applied_migrations(connection)

    for migration in migrations:
        recorded = applied.get(migration.version)
        if recorded is not None and recorded != migration.checksum:
            raise MigrationChecksumError(
                f"Migration checksum mismatch: {migration.version}"
            )

    applied_now: list[str] = []
    for migration in migrations:
        if migration.version in applied:
            continue
        sql = migration.path.read_text(encoding="utf-8")
        statements = split_sql(sql)
        started = time.perf_counter()
        with transaction(connection):
            for statement in statements:
                connection.execute(statement)
            elapsed_ms = int((time.perf_counter() - started) * 1000)
            connection.execute(
                """
                INSERT INTO schema_migrations
                    (version, checksum, applied_at, execution_ms)
                VALUES (?, ?, ?, ?)
                """,
                (
                    migration.version,
                    migration.checksum,
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    elapsed_ms,
                ),
            )
        applied_now.append(migration.version)
    return applied_now


def migration_status(
    connection: sqlite3.Connection,
    directory: str | Path | None = None,
) -> MigrationStatus:
    migrations = discover_migrations(directory)
    applied = applied_migrations(connection)
    pending = tuple(
        migration.version for migration in migrations if migration.version not in applied
    )
    mismatches = tuple(
        migration.version
        for migration in migrations
        if migration.version in applied
        and applied[migration.version] != migration.checksum
    )
    return MigrationStatus(
        applied=tuple(applied),
        pending=pending,
        mismatches=mismatches,
    )
