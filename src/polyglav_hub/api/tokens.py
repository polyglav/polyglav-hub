from __future__ import annotations

from flask import Blueprint, Response, request

from ..auth import client_ip, current_user, login_required, user_agent
from ..db import get_db, transaction
from ..domain.audit import write_audit
from ..domain.tokens import create_token, list_tokens, revoke_token
from .responses import success

tokens_api = Blueprint("tokens_api", __name__, url_prefix="/api/v1/tokens")


@tokens_api.get("")
@login_required
def index() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    return success({"tokens": list_tokens(connection, user["id"])})


@tokens_api.post("")
@login_required
def create() -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    payload = request.get_json(silent=True) or {}
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        record, raw_token = create_token(
            connection,
            user["id"],
            payload.get("name"),
            scopes=payload.get("scopes"),
            expires_at=payload.get("expires_at"),
        )
        write_audit(
            connection,
            user["id"],
            "token.created",
            "api_token",
            record["id"],
            details={"name": record["name"], "scopes": record["scopes"]},
            ip_address=ip,
            user_agent=agent,
        )
    return success({"token": raw_token, "api_token": record}, 201)


@tokens_api.delete("/<token_id>")
@login_required
def revoke(token_id: str) -> tuple[Response, int]:
    user = current_user()
    assert user is not None
    connection = get_db()
    ip = client_ip()
    agent = user_agent()
    with transaction(connection):
        record = revoke_token(connection, user["id"], token_id)
        write_audit(
            connection,
            user["id"],
            "token.revoked",
            "api_token",
            record["id"],
            ip_address=ip,
            user_agent=agent,
        )
    return success({"ok": True})
