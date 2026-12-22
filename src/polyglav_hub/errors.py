from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from flask import Flask, Response, g, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

_HTTP_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    422: "validation_error",
    429: "rate_limited",
    500: "internal_error",
    502: "upstream_error",
}


class ApiError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status: int = 400,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = dict(details) if details is not None else None


def request_id() -> str:
    return str(g.get("request_id", ""))


def error_payload(
    code: str,
    message: str,
    details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "error": {
            "code": code,
            "message": message,
        },
        "meta": {
            "request_id": request_id(),
        },
    }
    if details is not None:
        payload["error"]["details"] = dict(details)
    return payload


def json_error(
    code: str,
    message: str,
    status: int,
    details: Mapping[str, Any] | None = None,
) -> tuple[Response, int]:
    response = jsonify(error_payload(code, message, details))
    response.status_code = status
    response.headers["Cache-Control"] = "no-store"
    return response, status


def _is_api_request() -> bool:
    return request.path == "/api" or request.path.startswith("/api/")


def _http_code(error: HTTPException) -> str:
    return _HTTP_CODES.get(error.code or 500, "http_error")


def _plain_error(message: str, status: int) -> Response:
    response = Response(message, status=status, mimetype="text/plain")
    response.headers["Cache-Control"] = "no-store"
    return response


def register_error_handlers(app: Flask) -> None:
    def _web_error(status: int, message: str) -> Response:
        if status in {403, 404, 500}:
            return Response(
                render_template(f"errors/{status}.html"),
                status=status,
                mimetype="text/html",
            )
        return _plain_error(message, status)

    @app.errorhandler(ApiError)
    def handle_api_error(error: ApiError) -> tuple[Response, int] | Response:
        if _is_api_request():
            return json_error(error.code, error.message, error.status, error.details)
        return _web_error(error.status, error.message)

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException) -> tuple[Response, int] | Response:
        status = error.code or 500
        if _is_api_request():
            return json_error(_http_code(error), error.description or "", status)
        return _web_error(status, f"{status} {error.name}")

    @app.errorhandler(Exception)
    def handle_unexpected_error(error: Exception) -> tuple[Response, int] | Response:
        app.logger.exception("Unhandled error")
        if app.config.get("TESTING"):
            raise error
        if _is_api_request():
            return json_error("internal_error", "Internal server error", 500)
        return _web_error(500, "Internal server error")
