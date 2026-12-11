from __future__ import annotations

from flask import Blueprint, Response, request

from ..auth import app_required, client_ip, current_user, login_required, user_agent
from ..db import get_db, transaction
from ..domain.access_requests import (
    approve_access_request,
    cancel_access_request,
    deny_access_request,
    list_app_access_requests,
    list_user_access_requests,
    request_app_access,
)
from ..domain.audit import write_audit
from .responses import success

access_requests_api = Blueprint("access_requests_api", __name__)


@access_requests_api.get("/api/v1/me/access-requests")
@login_required
def mine() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    return success({"access_requests": list_user_access_requests(get_db(), user["id"])})


@access_requests_api.post("/api/v1/apps/<app_id>/access-requests")
@login_required
def create(app_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    with transaction(connection):
        item = request_app_access(
            connection,
            app_id,
            user["id"],
            payload.get("message", ""),
        )
        write_audit(
            connection,
            user["id"],
            "access_request.created",
            "app_access_request",
            item["id"],
            app_id=app_id,
            details={"status": item["status"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"access_request": item}, 201)


@access_requests_api.get("/api/v1/apps/<app_id>/access-requests")
@app_required("app.members.read")
def index(app_id: str) -> tuple[Response, int]:
    status = request.args.get("status")
    return success(
        {"access_requests": list_app_access_requests(get_db(), app_id, status=status)}
    )


@access_requests_api.post("/api/v1/apps/<app_id>/access-requests/<request_id>/approve")
@app_required("app.members.manage")
def approve(app_id: str, request_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        item = approve_access_request(connection, app_id, request_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "access_request.approved",
            "app_access_request",
            item["id"],
            app_id=app_id,
            details={"user_id": item["user_id"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"access_request": item})


@access_requests_api.post("/api/v1/apps/<app_id>/access-requests/<request_id>/deny")
@app_required("app.members.manage")
def deny(app_id: str, request_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        item = deny_access_request(connection, app_id, request_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "access_request.denied",
            "app_access_request",
            item["id"],
            app_id=app_id,
            details={"user_id": item["user_id"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"access_request": item})


@access_requests_api.post("/api/v1/apps/<app_id>/access-requests/<request_id>/cancel")
@login_required
def cancel(app_id: str, request_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        item = cancel_access_request(connection, app_id, request_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "access_request.cancelled",
            "app_access_request",
            item["id"],
            app_id=app_id,
            details={"status": item["status"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"access_request": item})
