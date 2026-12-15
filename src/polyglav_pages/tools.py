from __future__ import annotations

from typing import Any

from polyglav_hub.db import transaction
from polyglav_hub.domain.permissions import app_access
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.dependencies import app_declares_module

from . import services as pages
from polyglav_blocks import services as blocks


def _context(context: Any, permission: str) -> tuple[str, str]:
    if not isinstance(context, dict):
        raise ApiError("validation_error", "Tool context is required", 422)
    app_id = str(context.get("app_id") or "")
    user_id = str(context.get("user_id") or "")
    if not app_id or not user_id:
        raise ApiError("validation_error", "Trusted app and user context are required", 422)
    app_access(context["connection"], app_id, user_id, permission)
    if not app_declares_module(context["connection"], app_id, "pages"):
        raise ApiError("not_found", "Module is not available for this app", 404)
    return app_id, user_id


def _args(arguments: Any) -> dict[str, Any]:
    if not isinstance(arguments, dict):
        raise ApiError("validation_error", "Tool arguments must be an object", 422)
    return arguments


def _search(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, _user_id = _context(context, "content.read")
    args = _args(arguments)
    query = str(args.get("query") or "").strip().lower()[:100]
    try:
        limit = max(1, min(int(args.get("limit", 20)), 50))
    except (TypeError, ValueError):
        raise ApiError("validation_error", "limit must be an integer", 422) from None
    pages_list = pages.list_pages(context["connection"], app_id)
    rows = context["connection"].execute(
        """
        SELECT container_id, text FROM blocks
        WHERE app_id = ? AND container_type = 'pages.page' AND deleted_at IS NULL
        """,
        (app_id,),
    ).fetchall()
    block_text: dict[str, list[str]] = {}
    for row in rows:
        text = str(row["text"] or "")
        if query and query in text.lower():
            block_text.setdefault(str(row["container_id"]), []).append(text[:200])
    results = []
    for page in pages_list:
        title = str(page["title"])
        matched_blocks = block_text.get(page["id"], [])
        if query and query not in title.lower() and not matched_blocks:
            continue
        results.append(
            {
                "id": page["id"],
                "title": title,
                "kind": page["kind"],
                "parent_id": page["parent_id"],
                "matches": matched_blocks[:3],
            }
        )
        if len(results) >= limit:
            break
    return {"pages": results, "limit": limit}


def _get(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, _user_id = _context(context, "content.read")
    args = _args(arguments)
    page_id = str(args.get("page_id") or "")
    page = pages.page_dict(pages.require_page(context["connection"], app_id, page_id))
    blocks_list = blocks.list_blocks(
        context["connection"], app_id, "pages.page", page_id
    )
    return {"page": page, "blocks": blocks_list}


def _create(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, user_id = _context(context, "content.write")
    args = _args(arguments)
    connection = context["connection"]
    with transaction(connection):
        page = pages.create_page(
            connection,
            app_id,
            user_id,
            args.get("title"),
            parent_id=args.get("parent_id"),
            kind=args.get("kind") or "document",
            metadata=args.get("metadata"),
        )
    return {"page": page}


def _update(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, _user_id = _context(context, "content.write")
    args = _args(arguments)
    allowed = {"title", "icon", "kind", "metadata", "parent_id"}
    unexpected = sorted(key for key in args if key not in allowed and key != "page_id")
    if unexpected:
        raise ApiError("validation_error", "Unsupported page fields", 422, {"fields": unexpected})
    connection = context["connection"]
    with transaction(connection):
        page = pages.update_page(
            connection,
            app_id,
            str(args.get("page_id") or ""),
            title=args.get("title") if "title" in args else None,
            icon=args.get("icon") if "icon" in args else None,
            kind=args.get("kind") if "kind" in args else None,
            metadata=args.get("metadata") if "metadata" in args else None,
            parent_id=args.get("parent_id") if "parent_id" in args else ...,
        )
    return {"page": page}


def _create_block(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, user_id = _context(context, "content.write")
    args = _args(arguments)
    connection = context["connection"]
    with transaction(connection):
        block = blocks.create_block(
            connection,
            app_id,
            "pages.page",
            str(args.get("page_id") or ""),
            user_id,
            args.get("type"),
            args.get("text", ""),
            properties=args.get("properties"),
        )
    return {"block": block}


def _update_block(context: Any, arguments: Any) -> dict[str, Any]:
    app_id, _user_id = _context(context, "content.write")
    args = _args(arguments)
    connection = context["connection"]
    with transaction(connection):
        block = blocks.update_block(
            connection,
            app_id,
            str(args.get("block_id") or ""),
            block_type=args.get("type") if "type" in args else None,
            text=args.get("text") if "text" in args else None,
            properties=args.get("properties") if "properties" in args else None,
        )
    return {"block": block}


def page_tools() -> list[dict[str, Any]]:
    return [
        {
            "key": "pages.search",
            "name": "Search pages",
            "description": "Search active pages and block text in the current app.",
            "parameters": {"query": "string", "limit": "integer"},
            "handler": _search,
        },
        {
            "key": "pages.get",
            "name": "Read page",
            "description": "Read a page and its ordered blocks.",
            "parameters": {"page_id": "string"},
            "handler": _get,
        },
        {
            "key": "pages.create",
            "name": "Create page",
            "description": "Create a page in the current app.",
            "parameters": {"title": "string", "parent_id": "string", "kind": "string"},
            "handler": _create,
        },
        {
            "key": "pages.update",
            "name": "Update page",
            "description": "Update page title, icon, kind, metadata, or parent.",
            "parameters": {"page_id": "string"},
            "handler": _update,
        },
        {
            "key": "pages.create_block",
            "name": "Create page block",
            "description": "Create a validated block on a page.",
            "parameters": {"page_id": "string", "type": "string", "text": "string"},
            "handler": _create_block,
        },
        {
            "key": "pages.update_block",
            "name": "Update page block",
            "description": "Update block text, type, or properties.",
            "parameters": {"block_id": "string"},
            "handler": _update_block,
        },
    ]
