from __future__ import annotations

from pathlib import Path

import pytest

from polyglav_hub.db import connect, row_to_dict, transaction


def test_connect_creates_parent_and_pragmas(tmp_path: Path) -> None:
    database = tmp_path / "nested" / "hub.sqlite3"
    connection = connect(database)
    try:
        assert database.exists()
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        connection.close()


def test_transaction_commits(tmp_path: Path) -> None:
    connection = connect(tmp_path / "hub.sqlite3")
    try:
        connection.execute("CREATE TABLE items (id TEXT PRIMARY KEY)")
        with transaction(connection):
            connection.execute("INSERT INTO items (id) VALUES ('a')")
        row = connection.execute("SELECT id FROM items").fetchone()
        assert row_to_dict(row) == {"id": "a"}
    finally:
        connection.close()


def test_transaction_rolls_back(tmp_path: Path) -> None:
    connection = connect(tmp_path / "hub.sqlite3")
    try:
        connection.execute("CREATE TABLE items (id TEXT PRIMARY KEY)")
        with pytest.raises(RuntimeError):
            with transaction(connection):
                connection.execute("INSERT INTO items (id) VALUES ('a')")
                raise RuntimeError("rollback")
        assert connection.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0
    finally:
        connection.close()


def test_row_to_dict_none() -> None:
    assert row_to_dict(None) is None
