from __future__ import annotations

from flask import Blueprint, Response, request

from polyglav_hub.api.responses import success
from polyglav_hub.auth import app_module_required, client_ip, current_user, user_agent
from polyglav_hub.db import get_db, transaction
from polyglav_hub.domain.audit import write_audit
from polyglav_hub.errors import ApiError

from . import services

blocks_api = Blueprint("blocks_api", __name__)


def _body() -> dict:
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ApiError("validation_error", "Request body must be an object", 422)
    return payload


@blocks_api.get("/api/v1/apps/<app_id>/block-types")
@app_module_required("blocks", "content.read")
def block_types(app_id: str) -> tuple[Response, int]:
    return success({"block_types": services.block_types()})


@blocks_api.get("/api/v1/apps/<app_id>/blocks/<container_type>/<container_id>")
@app_module_required("blocks", "content.read")
def index(app_id: str, container_type: str, container_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    return success(
        {
            "blocks": services.list_blocks(
                get_db(),
                app_id,
                container_type,
                container_id,
                actor_id=user["id"],
            )
        }
    )


@blocks_api.post("/api/v1/apps/<app_id>/blocks/<container_type>/<container_id>")
@app_module_required("blocks", "content.write")
def create(app_id: str, container_type: str, container_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        block = services.create_block(
            connection,
            app_id,
            container_type,
            container_id,
            user["id"],
            payload.get("type"),
            payload.get("text", ""),
            properties=payload.get("properties"),
            position=payload.get("position"),
        )
        write_audit(
            connection,
            user["id"],
            "block.created",
            "block",
            block["id"],
            app_id=app_id,
            details={"type": block["type"], "container_type": container_type},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"block": block}, 201)


@blocks_api.patch("/api/v1/apps/<app_id>/blocks/item/<block_id>")
@app_module_required("blocks", "content.write")
def update(app_id: str, block_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        block = services.update_block(
            connection,
            app_id,
            block_id,
            block_type=payload.get("type") if "type" in payload else None,
            text=payload.get("text") if "text" in payload else None,
            properties=payload.get("properties") if "properties" in payload else None,
        )
        write_audit(
            connection,
            user["id"],
            "block.updated",
            "block",
            block_id,
            app_id=app_id,
            details={"type": block["type"]},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"block": block})


@blocks_api.delete("/api/v1/apps/<app_id>/blocks/item/<block_id>")
@app_module_required("blocks", "content.write")
def delete(app_id: str, block_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    with transaction(connection):
        services.delete_block(connection, app_id, block_id, user["id"])
        write_audit(
            connection,
            user["id"],
            "block.deleted",
            "block",
            block_id,
            app_id=app_id,
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"ok": True})


@blocks_api.post(
    "/api/v1/apps/<app_id>/blocks/<container_type>/<container_id>/reorder"
)
@app_module_required("blocks", "content.write")
def reorder(app_id: str, container_type: str, container_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = _body()
    connection = get_db()
    with transaction(connection):
        blocks = services.reorder_blocks(
            connection,
            app_id,
            container_type,
            container_id,
            payload.get("block_ids"),
            user["id"],
        )
        write_audit(
            connection,
            user["id"],
            "blocks.reordered",
            "block",
            container_id,
            app_id=app_id,
            details={"container_type": container_type, "count": len(blocks)},
            ip_address=client_ip(),
            user_agent=user_agent(),
        )
    return success({"blocks": blocks})
