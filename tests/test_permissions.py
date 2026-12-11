from __future__ import annotations

import pytest
from flask import Flask, g
from flask.testing import FlaskClient

from polyglav_hub.auth import app_required, create_session, current_user
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.permissions import (
    ROLE_PERMISSIONS,
    app_access,
    can,
    require_permission,
)
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError


def _add_member(db, app_id: str, user_id: str, role: str) -> None:
    with transaction(db):
        db.execute(
            """
            INSERT INTO memberships (app_id, user_id, role, created_at, updated_at)
            VALUES (?, ?, ?, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')
            """,
            (app_id, user_id, role),
        )


def test_permission_matrix() -> None:
    assert set(ROLE_PERMISSIONS) == {"owner", "admin", "member", "guest"}
    assert can("owner", "app.delete")
    assert can("owner", "app.settings.manage")
    assert can("admin", "app.settings.manage")
    assert not can("admin", "app.delete")
    assert can("member", "content.write")
    assert not can("member", "app.members.manage")
    assert not can("member", "app.settings.manage")
    assert can("guest", "content.read")
    assert not can("guest", "content.write")
    assert not can("guest", "app.write")
    assert not can("unknown", "app.read")
    with pytest.raises(ApiError) as error:
        require_permission("guest", "app.write")
    assert error.value.status == 403
    with pytest.raises(ApiError):
        require_permission("unknown", "app.read")


def test_app_access_checks_membership_and_permission(db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        admin = create_user(db, "admin@example.com", "Admin", "a long password")
        member = create_user(db, "member@example.com", "Member", "a long password")
        guest = create_user(db, "guest@example.com", "Guest", "a long password")
        outsider = create_user(db, "out@example.com", "Out", "a long password")
        app = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages"})
    _add_member(db, app["id"], admin["id"], "admin")
    _add_member(db, app["id"], member["id"], "member")
    _add_member(db, app["id"], guest["id"], "guest")
    app_data, membership = app_access(db, app["id"], owner["id"], "app.delete")
    assert app_data["id"] == app["id"]
    assert membership["role"] == "owner"
    with pytest.raises(ApiError) as error:
        app_access(db, app["id"], admin["id"], "app.delete")
    assert error.value.status == 403
    assert app_access(db, app["id"], admin["id"], "app.settings.manage")
    with pytest.raises(ApiError) as error:
        app_access(db, app["id"], member["id"], "app.members.manage")
    assert error.value.details == {"permission": "app.members.manage"}
    with pytest.raises(ApiError) as error:
        app_access(db, app["id"], guest["id"], "content.write")
    assert error.value.status == 403
    with pytest.raises(ApiError) as error:
        app_access(db, app["id"], outsider["id"], "app.read")
    assert error.value.status == 403
    with pytest.raises(ApiError) as error:
        app_access(db, "missing-app", owner["id"], "app.read")
    assert error.value.status == 404


def test_app_required_decorator(app: Flask, db) -> None:
    @app.get("/api/v1/test-apps/<app_id>")
    @app_required("content.write")
    def protected_app(app_id: str):
        return {
            "app_id": app_id,
            "role": g.role,
            "user": current_user()["email"],
        }

    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        guest = create_user(db, "guest@example.com", "Guest", "a long password")
        outsider = create_user(db, "out@example.com", "Out", "a long password")
        team = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages", "join_policy": "open"})
        owner_session, owner_token = create_session(db, owner["id"])
        guest_row = create_user(db, "guest2@example.com", "Guest 2", "a long password")
    _add_member(db, team["id"], guest["id"], "guest")
    with transaction(db):
        guest_session, guest_token = create_session(db, guest["id"])
        outsider_session, outsider_token = create_session(db, outsider["id"])

    client: FlaskClient = app.test_client()
    assert client.get(f"/api/v1/test-apps/{team['id']}").status_code == 401
    client.set_cookie(app.config["AUTH_COOKIE_NAME"], owner_token)
    response = client.get(f"/api/v1/test-apps/{team['id']}")
    assert response.status_code == 200
    assert response.get_json()["role"] == "owner"
    client.set_cookie(app.config["AUTH_COOKIE_NAME"], guest_token)
    denied = client.get(f"/api/v1/test-apps/{team['id']}")
    assert denied.status_code == 403
    client.set_cookie(app.config["AUTH_COOKIE_NAME"], outsider_token)
    outsider_response = client.get(f"/api/v1/test-apps/{team['id']}")
    assert outsider_response.status_code == 403
    assert owner_session["id"] != guest_session["id"]
    assert owner_token != outsider_token
    assert guest_row["email"] == "guest2@example.com"
