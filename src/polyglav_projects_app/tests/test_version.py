from __future__ import annotations

import tomllib
from pathlib import Path

import polyglav_hub


def test_reported_hub_version_matches_project_version() -> None:
    data = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))
    assert polyglav_hub.__version__ == data["project"]["version"]
