from __future__ import annotations

from flask import Flask, g
from flask.testing import FlaskClient

from polyglav_hub.auth import (
    create_session,
    current_user,
    init_auth,
    login_required,
    resolve_session,
    revoke_session,
    revoke_user_sessions,
)
from polyglav_hub.db import transaction
from polyglav_hub.domain.users import create_user


def _create_user_and_session(app: Flask, db, email: str = "user@example.com"):
    with transaction(db):
        user = create_user(db, email, "User", "a long password")
        session, token = create_session(
            db,
            user["id"],
            lifetime_days=30,
            ip_address="127.0.0.1",
            user_agent="pytest",
        )
    return user, session, token


def test_create_and_resolve_session(db) -> None:
    with transaction(db):
        user = create_user(db, "user@example.com", "User", "a long password")
        session, token = create_session(db, user["id"], lifetime_days=2)
    assert session["user_id"] == user["id"]
    assert session["expires_at"] > session["created_at"]
    assert token not in str(session)
    resolved = resolve_session(db, token)
    assert resolved is not None
    assert resolved["id"] == session["id"]
    assert resolve_session(db, "wrong-token") is None


def test_revoked_and_expired_sessions_rejected(db) -> None:
    with transaction(db):
        user = create_user(db, "user@example.com", "User", "a long password")
        first, first_token = create_session(db, user["id"])
        second, second_token = create_session(db, user["id"])
        assert revoke_session(db, first["id"])
        assert not revoke_session(db, first["id"])
    assert resolve_session(db, first_token) is None
    assert resolve_session(db, second_token) is not None
    with transaction(db):
        revoked_count = revoke_user_sessions(db, user["id"], keep_session_id=second["id"])
    assert revoked_count == 0
    assert resolve_session(db, second_token) is not None
    with transaction(db):
        db.execute(
            "UPDATE user_sessions SET expires_at = ? WHERE id = ?",
            ("2020-01-01T00:00:00+00:00", second["id"]),
        )
    assert resolve_session(db, second_token) is None


def test_cookie_session_authenticates_route(app: Flask, db) -> None:
    @app.get("/api/v1/protected")
    @login_required
    def protected():
        return {"email": current_user()["email"], "session_id": g.session["id"]}

    user, session, token = _create_user_and_session(app, db)
    client: FlaskClient = app.test_client()
    client.set_cookie(app.config["AUTH_COOKIE_NAME"], token)
    response = client.get("/api/v1/protected")
    assert response.status_code == 200
    assert response.get_json() == {"email": user["email"], "session_id": session["id"]}


def test_missing_or_invalid_cookie_rejected(app: Flask) -> None:
    @app.get("/api/v1/protected")
    @login_required
    def protected():
        return {"ok": True}

    client: FlaskClient = app.test_client()
    response = client.get("/api/v1/protected")
    assert response.status_code == 401
    assert response.get_json()["error"]["code"] == "unauthorized"
    client.set_cookie(app.config["AUTH_COOKIE_NAME"], "missing-token")
    assert client.get("/api/v1/protected").status_code == 401


def test_init_auth_is_idempotent_on_app_factory(tmp_path) -> None:
    from polyglav_hub.app import create_app

    application = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test",
            "DATA_DIR": str(tmp_path / "data"),
            "DATABASE": str(tmp_path / "data" / "hub.sqlite3"),
            "LOG_LEVEL": "CRITICAL",
        }
    )
    assert hasattr(application, "before_request_funcs")
    init_auth(application)
