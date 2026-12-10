from __future__ import annotations

from pathlib import Path

from flask import Blueprint, Response, current_app, jsonify

from .. import __version__
from ..db import connect
from ..migrations import migration_status
from . import api_bp
from .responses import success

root_bp = Blueprint("health", __name__)


@root_bp.get("/healthz")
def healthz() -> Response:
    return jsonify({"status": "ok", "version": __version__})


@root_bp.get("/readyz")
def readyz() -> tuple[Response, int]:
    database = Path(str(current_app.config["DATABASE"]))
    if not database.exists():
        return jsonify({"status": "not_ready", "reason": "database_missing"}), 503
    connection = connect(database)
    try:
        status = migration_status(connection)
    finally:
        connection.close()
    if not status.ready:
        return (
            jsonify(
                {
                    "status": "not_ready",
                    "pending": list(status.pending),
                    "mismatches": list(status.mismatches),
                }
            ),
            503,
        )
    return jsonify({"status": "ready"}), 200


@api_bp.get("/meta")
def meta() -> tuple[Response, int]:
    return success(
        {
            "name": "polyglav-hub",
            "version": __version__,
            "api_version": "v1",
            "capabilities": ["health"],
        }
    )
