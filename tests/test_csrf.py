from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.api.responses import success


def _get_token(client: FlaskClient) -> str:
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.get_json()["data"]["csrf_token"]


def test_csrf_endpoint_sets_cookie(app: Flask, client: FlaskClient) -> None:
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    token = response.get_json()["data"]["csrf_token"]
    assert token
    cookie = response.headers["Set-Cookie"]
    assert app.config["CSRF_COOKIE_NAME"] in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie


def test_mutating_request_requires_matching_csrf(app: Flask, client: FlaskClient) -> None:
    @app.post("/api/v1/csrf-test")
    def csrf_test():
        return success({"ok": True})

    token = _get_token(client)
    response = client.post("/api/v1/csrf-test", json={})
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "csrf_failed"
    response = client.post("/api/v1/csrf-test", json={}, headers={"X-CSRF-Token": "wrong"})
    assert response.status_code == 403
    response = client.post("/api/v1/csrf-test", json={}, headers={"X-CSRF-Token": token})
    assert response.status_code == 200
    assert response.get_json()["data"] == {"ok": True}


def test_form_csrf_accepted(app: Flask, client: FlaskClient) -> None:
    @app.post("/api/v1/csrf-form")
    def csrf_form():
        return success({"ok": True})

    token = _get_token(client)
    response = client.post("/api/v1/csrf-form", data={"_csrf": token})
    assert response.status_code == 200


def test_safe_method_and_bearer_do_not_require_csrf(app: Flask, client: FlaskClient) -> None:
    @app.get("/api/v1/csrf-safe")
    def csrf_safe():
        return success({"ok": True})

    @app.post("/api/v1/csrf-bearer")
    def csrf_bearer():
        return success({"ok": True})

    assert client.get("/api/v1/csrf-safe").status_code == 200
    response = client.post(
        "/api/v1/csrf-bearer",
        json={},
        headers={"Authorization": "Bearer automation-token"},
    )
    assert response.status_code == 200
