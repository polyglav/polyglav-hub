from __future__ import annotations

from pathlib import Path

from flask import Flask

from polyglav_hub.api.responses import success
from polyglav_hub.app import create_app
from polyglav_hub.errors import ApiError


def _make_app(tmp_path: Path) -> Flask:
    return create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "DATA_DIR": str(tmp_path / "data"),
            "DATABASE": str(tmp_path / "data" / "hub.sqlite3"),
        }
    )


def test_data_directory_is_created(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    assert Path(app.config["DATA_DIR"]).is_dir()
    assert Path(app.config["DATABASE"]).is_absolute()


def test_success_envelope(tmp_path: Path) -> None:
    app = _make_app(tmp_path)

    @app.get("/api/v1/test-ok")
    def test_ok() -> tuple:
        return success({"ok": True})

    response = app.test_client().get("/api/v1/test-ok")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["data"] == {"ok": True}
    assert "meta" in payload


def test_api_not_found_uses_error_envelope(tmp_path: Path) -> None:
    response = _make_app(tmp_path).test_client().get("/api/v1/missing")
    assert response.status_code == 404
    payload = response.get_json()
    assert payload["error"]["code"] == "not_found"
    assert "meta" in payload


def test_api_error_uses_error_envelope(tmp_path: Path) -> None:
    app = _make_app(tmp_path)

    @app.get("/api/v1/test-error")
    def test_error() -> None:
        raise ApiError("conflict", "A conflict occurred", 409)

    response = app.test_client().get("/api/v1/test-error")
    assert response.status_code == 409
    payload = response.get_json()
    assert payload["error"]["code"] == "conflict"
    assert payload["error"].get("details") is None
