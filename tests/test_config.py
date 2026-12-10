from __future__ import annotations

from pathlib import Path

import pytest

from polyglav_hub.config import DEFAULT_CONFIG, load_config


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(Path(__file__).parent)
    config = load_config(environ={})
    assert config["SECRET_KEY"] == DEFAULT_CONFIG["SECRET_KEY"]
    assert config["PORT"] == 8080
    assert config["ALLOW_REGISTRATION"] is True
    assert config["DATABASE"].endswith("hub.sqlite3")


def test_environment_overrides() -> None:
    config = load_config(
        environ={
            "POLYGLAV_HUB_PORT": "9000",
            "POLYGLAV_HUB_ALLOW_REGISTRATION": "false",
            "POLYGLAV_HUB_DATA_DIR": "/tmp/polyglav-hub-test",
            "POLYGLAV_HUB_SECRET_KEY": "env-secret",
        }
    )
    assert config["PORT"] == 9000
    assert config["ALLOW_REGISTRATION"] is False
    assert config["DATA_DIR"] == "/tmp/polyglav-hub-test"
    assert config["SECRET_KEY"] == "env-secret"
    assert config["DATABASE"] == "/tmp/polyglav-hub-test/hub.sqlite3"


def test_toml_overrides(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('port = 9001\nsecret_key = "file-secret"\n', encoding="utf-8")
    config = load_config(path, environ={})
    assert config["PORT"] == 9001
    assert config["SECRET_KEY"] == "file-secret"


def test_environment_wins_over_toml(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("port = 9001\n", encoding="utf-8")
    config = load_config(path, environ={"POLYGLAV_HUB_PORT": "9002"})
    assert config["PORT"] == 9002


def test_missing_config_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "missing.toml", environ={})


def test_invalid_boolean() -> None:
    with pytest.raises(ValueError):
        load_config(environ={"POLYGLAV_HUB_ALLOW_REGISTRATION": "maybe"})
