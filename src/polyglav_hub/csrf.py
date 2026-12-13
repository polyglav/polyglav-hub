from __future__ import annotations

import secrets

from flask import Flask, Response, current_app, g, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .errors import ApiError

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
_CSRF_MAX_AGE = 86400


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(
        str(current_app.config["SECRET_KEY"]),
        salt="polyglav-hub-csrf",
    )


def generate_csrf_token() -> str:
    nonce = secrets.token_urlsafe(24)
    return _serializer().dumps({"nonce": nonce})


def verify_csrf_token(token: str) -> bool:
    if not token:
        return False
    try:
        payload = _serializer().loads(token, max_age=_CSRF_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return False
    return isinstance(payload, dict) and bool(payload.get("nonce"))


def _cookie_name() -> str:
    return str(current_app.config["CSRF_COOKIE_NAME"])


def set_csrf_cookie(response: Response, token: str) -> Response:
    response.set_cookie(
        key=_cookie_name(),
        value=token,
        max_age=_CSRF_MAX_AGE,
        httponly=True,
        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE")),
        samesite="Lax",
        path="/",
    )
    return response


def clear_csrf_cookie(response: Response) -> Response:
    response.delete_cookie(
        key=_cookie_name(),
        httponly=True,
        secure=bool(current_app.config.get("SESSION_COOKIE_SECURE")),
        samesite="Lax",
        path="/",
    )
    return response


def current_csrf_token() -> str | None:
    token = g.get("csrf_token")
    if token:
        return str(token)
    cookie = request.cookies.get(_cookie_name(), "")
    if verify_csrf_token(cookie):
        return cookie
    return None


def issue_csrf_token() -> str:
    token = generate_csrf_token()
    g.csrf_token = token
    return token


def ensure_csrf_token() -> str:
    token = g.get("csrf_token")
    if token:
        return str(token)
    cookie = request.cookies.get(_cookie_name(), "")
    if cookie and verify_csrf_token(cookie):
        g.csrf_token = cookie
        return cookie
    return issue_csrf_token()


def _request_csrf_token() -> str:
    header = request.headers.get("X-CSRF-Token", "").strip()
    if header:
        return header
    if request.form:
        return str(request.form.get("_csrf", "")).strip()
    return ""


def _skip_for_bearer() -> bool:
    authorization = request.headers.get("Authorization", "")
    return authorization.startswith("Bearer ")


def init_csrf(app: Flask) -> None:
    @app.before_request
    def protect_csrf() -> None:
        if request.method in _SAFE_METHODS:
            if not request.path.startswith("/api/"):
                ensure_csrf_token()
            return
        if _skip_for_bearer():
            return
        cookie_token = request.cookies.get(_cookie_name(), "")
        supplied = _request_csrf_token()
        if (
            not cookie_token
            or not supplied
            or not secrets.compare_digest(cookie_token, supplied)
            or not verify_csrf_token(cookie_token)
        ):
            raise ApiError(
                "csrf_failed",
                "CSRF token missing or invalid",
                403,
            )

    @app.after_request
    def expose_web_csrf_cookie(response: Response) -> Response:
        if request.path.startswith("/api/") or request.path.startswith("/static/"):
            return response
        token = g.get("csrf_token")
        if token and request.cookies.get(_cookie_name()) != token:
            set_csrf_cookie(response, str(token))
        return response
