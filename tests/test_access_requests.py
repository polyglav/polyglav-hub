from __future__ import annotations

import pytest
from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.auth import create_session
from polyglav_hub.db import transaction
from polyglav_hub.domain.access_requests import (
    approve_access_request,
    cancel_access_request,
    deny_access_request,
    list_app_access_requests,
    request_app_access,
)
from polyglav_hub.domain.apps import get_membership, install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError


def _app(db):
    owner = create_user(db, "owner@example.com", "Owner", "a long password")
    requester = create_user(db, "requester@example.com", "Requester", "a long password")
    app = install_app(
        db,
        owner["id"],
        {"key": "pages", "name": "Pages", "slug": "pages"},
    )
    return owner, requester, app


def _token(db, user_id: str) -> str:
    _session, token = create_session(db, user_id)
    return token


def _auth(app: Flask, client: FlaskClient, token: str) -> str:
    client.set_cookie(app.config["AUTH_COOKIE_NAME"], token)
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.get_json()["data"]["csrf_token"]


def test_request_approve_and_deny_rules(db) -> None:
    with transaction(db):
        owner, requester, app = _app(db)
        request = request_app_access(db, app["id"], requester["id"], "Please add me")
        assert request["status"] == "pending"
        assert list_app_access_requests(db, app["id"], status="pending")[0]["id"] == request["id"]
        with pytest.raises(ApiError) as error:
            request_app_access(db, app["id"], requester["id"])
        assert error.value.status == 409
        approved = approve_access_request(db, app["id"], request["id"], owner["id"])
        assert approved["status"] == "approved"
        assert get_membership(db, app["id"], requester["id"])["role"] == "member"
        with pytest.raises(ApiError) as error:
            approve_access_request(db, app["id"], request["id"], owner["id"])
        assert error.value.status == 409
    with transaction(db):
        denied_request = request_app_access(db, app["id"], create_user(
            db, "outsider@example.com", "Outsider", "a long password"
        )["id"])
        denied = deny_access_request(db, app["id"], denied_request["id"], owner["id"])
        assert denied["status"] == "denied"


def test_request_validation_and_cancel_ownership(db) -> None:
    with transaction(db):
        owner, requester, app = _app(db)
        other = create_user(db, "other@example.com", "Other", "a long password")
        request = request_app_access(db, app["id"], requester["id"])
        with pytest.raises(ApiError) as error:
            cancel_access_request(db, app["id"], request["id"], other["id"])
        assert error.value.status == 403
        cancelled = cancel_access_request(db, app["id"], request["id"], requester["id"])
        assert cancelled["status"] == "cancelled"
        with pytest.raises(ApiError) as error:
            request_app_access(db, app["id"], owner["id"])
        assert error.value.status == 409
    with transaction(db):
        with pytest.raises(ApiError) as error:
            request_app_access(db, "missing-app", requester["id"])
        assert error.value.status == 404
        with pytest.raises(ApiError) as error:
            request_app_access(db, app["id"], other["id"], "x" * 1001)
        assert error.value.status == 422


def test_access_request_api_and_permissions(app: Flask, client: FlaskClient, db) -> None:
    with transaction(db):
        owner, requester, app_instance = _app(db)
        outsider = create_user(db, "outsider@example.com", "Outsider", "a long password")
        owner_token = _token(db, owner["id"])
        requester_token = _token(db, requester["id"])
        outsider_token = _token(db, outsider["id"])
    token = _auth(app, client, requester_token)
    response = client.post(
        f"/api/v1/apps/{app_instance['id']}/access-requests",
        json={"message": "Hello"},
        headers={"X-CSRF-Token": token},
    )
    assert response.status_code == 201
    request_id = response.get_json()["data"]["access_request"]["id"]
    assert client.get("/api/v1/me/access-requests").get_json()["data"]["access_requests"][0][
        "id"
    ] == request_id
    assert client.get(f"/api/v1/apps/{app_instance['id']}/access-requests").status_code == 403
    _auth(app, client, outsider_token)
    assert client.post(
        f"/api/v1/apps/{app_instance['id']}/access-requests/{request_id}/approve",
        headers={"X-CSRF-Token": token},
    ).status_code == 403
    token = _auth(app, client, owner_token)
    listed = client.get(f"/api/v1/apps/{app_instance['id']}/access-requests?status=pending")
    assert listed.get_json()["data"]["access_requests"][0]["id"] == request_id
    approved = client.post(
        f"/api/v1/apps/{app_instance['id']}/access-requests/{request_id}/approve",
        headers={"X-CSRF-Token": token},
    )
    assert approved.status_code == 200
    assert approved.get_json()["data"]["access_request"]["status"] == "approved"
    assert client.get(f"/api/v1/apps/{app_instance['id']}/access-requests/missing/deny").status_code == 405
    assert client.post(
        f"/api/v1/apps/{app_instance['id']}/access-requests/{request_id}/deny",
        headers={"X-CSRF-Token": token},
    ).status_code == 409
