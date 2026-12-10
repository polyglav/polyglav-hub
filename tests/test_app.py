from __future__ import annotations

from pathlib import Path

from flask import Flask

from polyglav_hub import __version__
from polyglav_hub.api.responses import success
from polyglav_hub.app import create_app
from polyglav_hub.db import connect
from polyglav_hub.errors import ApiError
from polyglav_hub.migrations import apply_migrations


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


def test_request_id_is_echoed(tmp_path: Path) -> None:
    response = _make_app(tmp_path).test_client().get(
        "/api/v1/missing", headers={"X-Request-ID": "test-request-id"}
    )
    assert response.headers["X-Request-ID"] == "test-request-id"
    assert response.get_json()["meta"]["request_id"] == "test-request-id"


def test_success_envelope(tmp_path: Path) -> None:
    app = _make_app(tmp_path)

    @app.get("/api/v1/test-ok")
    def test_ok() -> tuple:
        return success({"ok": True})

    response = app.test_client().get("/api/v1/test-ok")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["data"] == {"ok": True}
    assert payload["meta"]["request_id"]


def test_api_not_found_uses_error_envelope(tmp_path: Path) -> None:
    response = _make_app(tmp_path).test_client().get("/api/v1/missing")
    assert response.status_code == 404
    payload = response.get_json()
    assert payload["error"]["code"] == "not_found"
    assert payload["meta"]["request_id"]


def test_security_headers(tmp_path: Path) -> None:
    response = _make_app(tmp_path).test_client().get("/api/v1/missing")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
    assert response.headers["Cache-Control"] == "no-store"


def test_hsts_only_when_preferred(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    response = app.test_client().get("/api/v1/missing", base_url="https://localhost")
    assert "Strict-Transport-Security" not in response.headers
    app.config["PREFER_SECURE_URLS"] = True
    response = app.test_client().get("/api/v1/missing", base_url="https://localhost")
    assert response.headers["Strict-Transport-Security"].startswith("max-age=31536000")


def test_health(tmp_path: Path) -> None:
    response = _make_app(tmp_path).test_client().get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "version": __version__}


def test_api_meta(tmp_path: Path) -> None:
    response = _make_app(tmp_path).test_client().get("/api/v1/meta")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["data"]["name"] == "polyglav-hub"
    assert payload["data"]["api_version"] == "v1"
    assert payload["data"]["capabilities"] == ["health"]
    assert payload["meta"]["request_id"]


def test_readyz_reports_missing_database(tmp_path: Path) -> None:
    response = _make_app(tmp_path).test_client().get("/readyz")
    assert response.status_code == 503
    assert response.get_json()["reason"] == "database_missing"


def test_readyz_reports_ready_after_migrations(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    connection = connect(app.config["DATABASE"])
    try:
        apply_migrations(connection)
    finally:
        connection.close()
    response = app.test_client().get("/readyz")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ready"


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
