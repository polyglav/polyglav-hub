from __future__ import annotations

from flask import Blueprint, Response, current_app, request

from ..auth import current_user, login_required
from ..db import get_db
from ..domain.apps import require_app
from ..domain.permissions import app_access
from ..domain.search import search_documents, web_search
from ..errors import ApiError
from .responses import success

search_api = Blueprint("search_api", __name__, url_prefix="/api/v1/search")


def _bounded_args() -> tuple[int, int]:
    try:
        limit = int(request.args.get("limit", 50))
        offset = int(request.args.get("offset", 0))
    except ValueError:
        raise ApiError("validation_error", "limit and offset must be integers", 422) from None
    return max(1, min(limit, 100)), max(0, offset)


@search_api.get("")
@login_required
def search() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    query = str(request.args.get("q") or "").strip()
    scope = request.args.get("scope", "global")
    if scope not in {"app", "global", "web"}:
        raise ApiError("validation_error", "Unknown search scope", 422, {"field": "scope"})
    app_id = str(request.args.get("app_id") or "").strip() or None
    limit, offset = _bounded_args()
    connection = get_db()
    if scope == "app":
        if not app_id:
            raise ApiError("validation_error", "app_id is required for app search", 422, {"field": "app_id"})
        require_app(connection, app_id)
        app_access(connection, app_id, user["id"], "app.read")
        results = search_documents(
            connection,
            query,
            user_id=user["id"],
            app_id=app_id,
            limit=limit,
            offset=offset,
        )
    elif scope == "global":
        results = search_documents(
            connection,
            query,
            user_id=user["id"],
            limit=limit,
            offset=offset,
        )
    else:
        results = []
    endpoint = str(current_app.config.get("WEB_SEARCH_URL") or "")
    token = str(current_app.config.get("WEB_SEARCH_TOKEN") or "")
    web_results = web_search(query, endpoint=endpoint, token=token) if scope == "web" and query else []
    return success(
        {
            "query": query,
            "scope": scope,
            "results": results,
            "web_results": web_results,
            "web_configured": bool(endpoint),
            "limit": limit,
            "offset": offset,
        }
    )
