from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest
from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.app import create_app
from polyglav_hub.db import connect
from polyglav_hub.domain.rate_limit import login_limiter, register_limiter
from polyglav_hub.migrations import apply_migrations

os.environ.setdefault(
    "POLYGLAV_HUB_CONFIG",
    str(Path(__file__).parent / "tests" / "fixtures" / "empty-config.toml"),
)


@pytest.fixture(autouse=True)
def reset_rate_limits() -> None:
    login_limiter.reset()
    register_limiter.reset()


@pytest.fixture
def app(tmp_path: Path) -> Flask:
    data_dir = tmp_path / "data"
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATA_DIR": str(data_dir),
            "DATABASE": str(data_dir / "hub.sqlite3"),
            "LOG_LEVEL": "CRITICAL",
        }
    )


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    return app.test_client()


@pytest.fixture
def csrf(client: FlaskClient) -> str:
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.get_json()["data"]["csrf_token"]


@pytest.fixture
def db(app: Flask) -> sqlite3.Connection:
    connection = connect(app.config["DATABASE"])
    apply_migrations(connection)
    yield connection
    connection.close()
