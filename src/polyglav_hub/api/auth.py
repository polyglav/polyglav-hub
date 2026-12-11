from __future__ import annotations

from flask import Blueprint, Response

from ..csrf import issue_csrf_token, set_csrf_cookie
from .responses import success

auth_api = Blueprint("auth_api", __name__, url_prefix="/api/v1/auth")


@auth_api.get("/csrf")
def csrf_token() -> tuple[Response, int]:
    token = issue_csrf_token()
    response, status = success({"csrf_token": token})
    set_csrf_cookie(response, token)
    return response, status
