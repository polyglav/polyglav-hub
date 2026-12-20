from __future__ import annotations

import json
from typing import Any

from flask import Blueprint, abort, flash, redirect, render_template, request
from polyglav_hub.i18n import t

from polyglav_hub.auth import client_ip, current_user, user_agent
from polyglav_hub.db import get_db, transaction
from polyglav_hub.domain.audit import write_audit
from polyglav_hub.domain.permissions import can
from polyglav_hub.errors import ApiError
from polyglav_hub.web import web_login_required
from polyglav_hub.web.apps import load_web_app
from polyglav_hub.domain.comments import list_comments
from polyglav_hub.domain.revisions import promote_revision, restore_revision
from polyglav_pages import services as pages
from polyglav_pages.links import backlinks as page_backlinks
from polyglav_pages.revisions import history as page_history, page_revision_changes, snapshot_page
from polyglav_pages.trash import delete_page
from polyglav_blocks import services as blocks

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


def decorate_blocks(
    connection, app_data: dict[str, Any], blocks_list: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    decorated = []
    for item in blocks_list:
        block = dict(item)
        display: dict[str, Any] = {}
        if block["type"] == "page_link":
            target_id = str((block.get("properties") or {}).get("page_id") or "")
            target = connection.execute(
                "SELECT id, title FROM pages WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
                (target_id, app_data["id"]),
            ).fetchone()
            if target is None:
                display = {"missing": True, "page_id": target_id}
            else:
                display = {
                    "missing": False,
                    "page_id": target["id"],
                    "title": target["title"],
                    "url": f"/a/{app_data['slug']}/pages/{target['id']}",
                }
        elif block["type"] in {"file", "image"}:
            file_id = str((block.get("properties") or {}).get("file_id") or "")
            file_row = connection.execute(
                "SELECT id, filename, content_type FROM files WHERE id = ? AND app_id = ? AND deleted_at IS NULL",
                (file_id, app_data["id"]),
            ).fetchone()
            if file_row is None:
                display = {"missing": True, "file_id": file_id}
            else:
                display = {
                    "missing": False,
                    "file_id": file_row["id"],
                    "filename": file_row["filename"],
                    "is_image": str(file_row["content_type"]).startswith("image/"),
                    "url": f"/api/v1/apps/{app_data['id']}/files/{file_row['id']}",
                }
        if display:
            block["display"] = display
        decorated.append(block)
    return decorated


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




def mention_users(connection, app_id: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT users.email, users.display_name
        FROM memberships JOIN users ON users.id = memberships.user_id
        WHERE memberships.app_id = ?
        ORDER BY users.display_name ASC, users.email ASC
        LIMIT 50
        """,
        (app_id,),
    ).fetchall()
    return [
        {"email": str(row["email"]), "display_name": str(row["display_name"])}
        for row in rows
    ]


@pages_app_web.get("/a/<slug>/pages/<page_id>")
@web_login_required
def editor(slug: str, page_id: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    try:
        row = pages.require_page(connection, app_data["id"], page_id)
        page = pages.page_dict(row) or {}
        blocks_list = blocks.list_blocks(
            connection,
            app_data["id"],
            "pages.page",
            page_id,
            actor_id=str((current_user() or {}).get("id") or ""),
        )
        revisions = page_history(connection, app_data["id"], page_id, limit=1)
        blocks_list = decorate_blocks(connection, app_data, blocks_list)
        block_types = blocks.block_types()
        all_pages = pages.list_pages(connection, app_data["id"])
        page_options = [
            {
                "id": item["id"],
                "title": item["title"],
                "url": f"/a/{app_data['slug']}/pages/{item['id']}",
            }
            for item in all_pages
            if item["id"] != page_id
        ]
        mention_pages = [
            {"id": item["id"], "title": item["title"]} for item in all_pages
        ]
        people = mention_users(connection, app_data["id"])
        user_id = str((current_user() or {}).get("id") or "")
        page_comments = list_comments(
            connection, app_data["id"], "pages.page", page_id, actor_id=user_id
        )
        block_comments = {
            block["id"]: list_comments(
                connection, app_data["id"], "pages.block", block["id"], actor_id=user_id
            )
            for block in blocks_list
        }
        block_comment_counts = {
            block_id: len(items) for block_id, items in block_comments.items()
        }
    except ApiError:
        abort(404)
    return render_template(
        "pages_app/editor.html",
        app=app_data,
        membership=membership,
        page=page,
        blocks=blocks_list,
        version=revisions[0]["revision_number"] if revisions else 0,
        block_types=block_types,
        page_options=page_options,
        page_comments=page_comments,
        block_comments=block_comments,
        block_comment_counts=block_comment_counts,
        mention_users=people,
        mention_pages=mention_pages,
        can_write=can(str(membership["role"]), "content.write"),
        can_moderate=str(membership["role"]) in {"owner", "admin"},
    )


@pages_app_web.post("/a/<slug>/pages")
@web_login_required
def create(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "content.write")
    parent_id = str(request.form.get("parent_id") or "").strip() or None
    title = str(request.form.get("title") or "").strip() or t("pages.untitled")
    try:
        with transaction(connection):
            page = pages.create_page(
                connection,
                app_data["id"],
                user["id"],
                title,
                parent_id=parent_id,
                kind=str(request.form.get("kind") or "document"),
            )
            _audit(connection, user["id"], "page.created", page["id"], app_data["id"])
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}")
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
    return redirect(f"/a/{slug}")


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
    return redirect(f"/a/{slug}")


@pages_app_web.get("/a/<slug>/pages/<page_id>/backlinks")
@web_login_required
def backlinks(slug: str, page_id: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    try:
        page = pages.page_dict(pages.require_page(connection, app_data["id"], page_id)) or {}
        items = page_backlinks(connection, app_data["id"], page_id)
    except ApiError:
        abort(404)
    return render_template(
        "pages_app/backlinks.html",
        app=app_data,
        membership=membership,
        page=page,
        backlinks=items,
    )


@pages_app_web.get("/a/<slug>/pages/<page_id>/history")
@web_login_required
def history(slug: str, page_id: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    revision_id = str(request.args.get("revision") or "").strip()
    if revision_id:
        return redirect(f"/a/{slug}/pages/{page_id}/history/version/{revision_id}")
    try:
        page = pages.page_dict(pages.require_page(connection, app_data["id"], page_id)) or {}
        revisions = page_history(connection, app_data["id"], page_id, limit=100)
    except ApiError:
        abort(404)
    for index, revision in enumerate(revisions):
        previous = revisions[index + 1] if index + 1 < len(revisions) else None
        revision["changes"] = page_revision_changes(revision, previous)
    return render_template(
        "pages_app/history.html",
        app=app_data,
        membership=membership,
        page=page,
        revisions=revisions,
        can_write=can(str(membership["role"]), "content.write"),
    )


@pages_app_web.get("/a/<slug>/pages/<page_id>/history/version/<revision_id>")
@web_login_required
def view_version(slug: str, page_id: str, revision_id: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    try:
        page = pages.page_dict(pages.require_page(connection, app_data["id"], page_id)) or {}
        revisions = page_history(connection, app_data["id"], page_id, limit=200)
    except ApiError:
        abort(404)
    selected_revision = None
    selected_changes: list[str] = []
    for index, revision in enumerate(revisions):
        previous = revisions[index + 1] if index + 1 < len(revisions) else None
        changes = page_revision_changes(revision, previous)
        if revision["id"] == revision_id:
            selected_revision = revision
            selected_changes = changes
    if selected_revision is None:
        abort(404)
    return render_template(
        "pages_app/version.html",
        app=app_data,
        membership=membership,
        page=page,
        revision=selected_revision,
        changes=selected_changes,
        can_write=can(str(membership["role"]), "content.write"),
    )


@pages_app_web.post("/a/<slug>/pages/<page_id>/history/mark-major")
@web_login_required
def mark_major(slug: str, page_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            pages.require_page(connection, app_data["id"], page_id)
            revisions = page_history(connection, app_data["id"], page_id, limit=1)
            if not revisions:
                snapshot_page(
                    connection,
                    app_data["id"],
                    page_id,
                    user["id"],
                    "version",
                    coalesce=False,
                )
                revisions = page_history(connection, app_data["id"], page_id, limit=1)
            revision = promote_revision(
                connection,
                app_data["id"],
                revisions[0]["id"],
                label=str(request.form.get("label") or "").strip(),
            )
            _audit(
                connection,
                user["id"],
                "page.version.marked_major",
                page_id,
                app_data["id"],
                {"revision_id": revision["id"]},
            )
    except ApiError as error:
        flash(error.message, "error")
    else:
        flash("Version marked major.", "success")
    return redirect(f"/a/{slug}/pages/{page_id}/history")


@pages_app_web.post("/a/<slug>/pages/<page_id>/history/<revision_id>/restore")
@web_login_required
def restore(slug: str, page_id: str, revision_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    try:
        with transaction(connection):
            pages.require_page(connection, app_data["id"], page_id)
            result = restore_revision(
                connection, app_data["id"], revision_id, actor_id=user["id"]
            )
            if result["revision"]["target_id"] != page_id:
                raise ApiError("not_found", "Revision not found for this page", 404)
            _audit(
                connection,
                user["id"],
                "page.restored",
                page_id,
                app_data["id"],
                {"revision_id": revision_id},
            )
    except ApiError as error:
        flash(error.message, "error")
    else:
        flash("Page restored.", "success")
    return redirect(f"/a/{slug}/pages/{page_id}/history")


@pages_app_web.get("/a/<slug>/pages/<page_id>/settings")
@web_login_required
def settings(slug: str, page_id: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    try:
        page = pages.page_dict(pages.require_page(connection, app_data["id"], page_id)) or {}
        kinds = pages.list_kinds(connection, app_data["id"])
        descendants = set(pages.descendants(connection, app_data["id"], page_id))
        parent_options = [
            item for item in pages.list_pages(connection, app_data["id"])
            if item["id"] not in descendants
        ]
    except ApiError:
        abort(404)
    return render_template(
        "pages_app/settings.html",
        app=app_data,
        membership=membership,
        page=page,
        kinds=kinds,
        parent_options=parent_options,
        metadata_json=json.dumps(page.get("metadata") or {}, indent=2),
        can_write=can(str(membership["role"]), "content.write"),
    )


@pages_app_web.post("/a/<slug>/pages/<page_id>/settings")
@web_login_required
def update_settings(slug: str, page_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "content.write")
    parent_id = str(request.form.get("parent_id") or "").strip() or None
    try:
        raw_metadata = str(request.form.get("metadata") or "{}")
        try:
            metadata = json.loads(raw_metadata)
        except ValueError as error:
            raise ApiError("validation_error", f"Metadata JSON is invalid: {error}", 422) from None
        with transaction(connection):
            page = pages.update_page(
                connection,
                app_data["id"],
                page_id,
                title=request.form.get("title"),
                icon=request.form.get("icon"),
                kind=request.form.get("kind"),
                metadata=metadata,
                parent_id=parent_id,
            )
            position_raw = str(request.form.get("position") or "").strip()
            if position_raw:
                try:
                    position = max(1, int(position_raw))
                except ValueError as error:
                    raise ApiError("validation_error", "Position must be an integer", 422) from error
                page = pages.move_page(connection, app_data["id"], page_id, parent_id, position)
            _audit(
                connection,
                user["id"],
                "page.updated",
                page_id,
                app_data["id"],
                {"fields": ["title", "icon", "kind", "metadata", "parent_id", "position"]},
            )
    except ApiError as error:
        flash(error.message, "error")
    else:
        flash("Page settings saved.", "success")
    return redirect(f"/a/{slug}/pages/{page_id}/settings")


def _schema_from_form(form) -> dict[str, Any]:
    keys = form.getlist("field_key")
    labels = form.getlist("field_label")
    types = form.getlist("field_type")
    required = form.getlist("field_required")
    fields = []
    for index, raw_key in enumerate(keys):
        key = str(raw_key or "").strip()
        if not key:
            continue
        fields.append(
            {
                "key": key,
                "label": str(labels[index] if index < len(labels) else "").strip() or key.title(),
                "type": str(types[index] if index < len(types) else "string"),
                "required": str(required[index] if index < len(required) else "0") == "1",
            }
        )
    return {"fields": fields}


@pages_app_web.get("/a/<slug>/page-kinds")
@web_login_required
def page_kinds(slug: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    return render_template(
        "pages_app/kinds.html",
        app=app_data,
        membership=membership,
        kinds=pages.list_kinds(connection, app_data["id"]),
        can_manage=can(str(membership["role"]), "app.settings.manage"),
    )


@pages_app_web.post("/a/<slug>/page-kinds")
@web_login_required
def create_page_kind(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.settings.manage")
    try:
        with transaction(connection):
            kind = pages.create_kind(
                connection,
                app_data["id"],
                request.form.get("key"),
                request.form.get("name"),
                _schema_from_form(request.form),
            )
            write_audit(
                connection,
                user["id"],
                "page_kind.created",
                "page_kind",
                kind["id"],
                app_id=app_data["id"],
                details={"key": kind["key"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
    else:
        flash("Page kind created.", "success")
    return redirect(f"/a/{slug}/page-kinds")


@pages_app_web.post("/a/<slug>/page-kinds/<kind_key>")
@web_login_required
def update_page_kind(slug: str, kind_key: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.settings.manage")
    try:
        with transaction(connection):
            kind = pages.update_kind(
                connection,
                app_data["id"],
                kind_key,
                name=request.form.get("name"),
                schema=_schema_from_form(request.form),
            )
            write_audit(
                connection,
                user["id"],
                "page_kind.updated",
                "page_kind",
                kind["id"],
                app_id=app_data["id"],
                details={"key": kind["key"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
    else:
        flash("Page kind updated.", "success")
    return redirect(f"/a/{slug}/page-kinds")
