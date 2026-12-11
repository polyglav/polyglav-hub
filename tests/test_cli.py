from __future__ import annotations

from pathlib import Path

import pytest

from polyglav_hub import __version__
from polyglav_hub.cli import build_parser, main


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    assert "polyglav-hub" in capsys.readouterr().out


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "usage:" in capsys.readouterr().out


def test_serve_parser() -> None:
    parser = build_parser()
    args = parser.parse_args(["serve", "--host", "0.0.0.0", "--port", "9000"])
    assert args.command == "serve"
    assert args.host == "0.0.0.0"
    assert args.port == 9000


def test_db_parser() -> None:
    parser = build_parser()
    args = parser.parse_args(["db", "--database", "hub.sqlite3", "upgrade"])
    assert args.command == "db"
    assert args.database == "hub.sqlite3"
    assert args.db_command == "upgrade"


def test_db_upgrade_and_status(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    database = tmp_path / "hub.sqlite3"
    assert main(["db", "--database", str(database), "upgrade"]) == 0
    assert "Applied " in capsys.readouterr().out
    assert main(["db", "--database", str(database), "status"]) == 0
    output = capsys.readouterr().out
    assert "Applied:" in output
    assert "0001_system_metadata" in output
    assert "0002_users" in output
    assert "Pending: 0" in output
