from __future__ import annotations

from typing import Any

from flask import Blueprint, flash, redirect, render_template, request

from polyglav_hub.auth import client_ip, current_user, user_agent
from polyglav_hub.db import get_db, transaction
from polyglav_hub.domain.audit import write_audit
from polyglav_hub.domain.permissions import can
from polyglav_hub.errors import ApiError
from polyglav_hub.web import web_login_required
from polyglav_hub.web.apps import load_web_app
from polyglav_pages import services as pages
from polyglav_pages.trash import delete_page

pages_app_web = Blueprint("pages_app_web", __name__)


def build_tree(pages_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    nodes = {
        item["id"]: {"page": item, "children": []}
        for item in pages_list
    }
    roots: list[dict[str, Any]] = []
    for item in pages_list:
        node = nodes[item["id"]]
        parent_id = item.get("parent_id")
        if parent_id and parent_id in nodes:
            nodes[parent_id]["children"].append(node)
        else:
            roots.append(node)
    return roots


def _audit(connection, user_id: str, action: str, entity_id: str, app_id: str, details=None):
    write_audit(
        connection,
        user_id,
        action,
        "page",
        entity_id,
        app_id=app_id,
        details=details or {},
        ip_address=client_ip(),
        user_agent=user_agent(),
    )


@pages_app_web.get("/a/<slug>/pages")
@web_login_required
def tree(slug: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    pages_list = pages.list_pages(connection, app_data["id"])
    return render_template(
        "pages_app/tree.html",
        app=app_data,
        membership=membership,
        pages=pages_list,
        nodes=build_tree(pages_list),
        selected_parent=str(request.args.get("parent") or ""),
        can_write=can(str(membership["role"]), "content.write"),
    )


@pages_app_web.post("/a/<slug>/pages")
@web_login_required
def create(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "content.write")
    parent_id = str(request.form.get("parent_id") or "").strip() or None
    try:
        with transaction(connection):
            page = pages.create_page(
                connection,
                app_data["id"],
                user["id"],
                request.form.get("title"),
                parent_id=parent_id,
                kind=str(request.form.get("kind") or "document"),
            )
            _audit(connection, user["id"], "page.created", page["id"], app_data["id"])
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/pages")
    return redirect(f"/a/{slug}/pages/{page['id']}")


@pages_app_web.post("/a/<slug>/pages/<page_id>/move")
@web_login_required
def move(slug: str, page_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    direction = str(request.form.get("direction") or "")
    try:
        with transaction(connection):
            page = pages.require_page(connection, app_data["id"], page_id)
            siblings = [
                item["id"]
                for item in pages.list_pages(connection, app_data["id"])
                if item["parent_id"] == page["parent_id"]
            ]
            if page_id not in siblings:
                raise ApiError("conflict", "Page is not in its sibling order", 409)
            index = siblings.index(page_id)
            target = index - 1 if direction == "up" else index + 1
            if 0 <= target < len(siblings):
                siblings[index], siblings[target] = siblings[target], siblings[index]
                pages.reorder_pages(connection, app_data["id"], page["parent_id"], siblings)
                _audit(
                    connection,
                    user["id"],
                    "page.moved",
                    page_id,
                    app_data["id"],
                    {"direction": direction},
                )
    except ApiError as error:
        flash(error.message, "error")
    return redirect(f"/a/{slug}/pages")


@pages_app_web.post("/a/<slug>/pages/<page_id>/delete")
@web_login_required
def delete(slug: str, page_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            entry = delete_page(connection, app_data["id"], page_id, user["id"])
            _audit(
                connection,
                user["id"],
                "page.deleted",
                page_id,
                app_data["id"],
                {"trash_entry_id": entry["id"]},
            )
    except ApiError as error:
        flash(error.message, "error")
    return redirect(f"/a/{slug}/pages")
