from __future__ import annotations

from pathlib import Path

from flask import Blueprint, abort, send_from_directory

from ..auth import current_user, login_required
from ..db import get_db
from ..domain.apps import get_app_by_slug, require_app
from ..domain.permissions import app_access
from ..errors import ApiError
from ..extensions.catalog import get_package
from ..extensions.dependencies import app_package_keys
from ..extensions.runtime import package_is_active

package_assets = Blueprint("package_assets", __name__)


def _package_used_by_app(
    connection,
    app_id: str,
    package_key: str,
) -> bool:
    require_app(connection, app_id)
    return package_key in app_package_keys(connection, app_id)

def _serve(package_key: str, filename: str):
    connection = get_db()
    package = get_package(connection, package_key)
    if package is None or not package_is_active(connection, package_key):
        abort(404)
    static_dir = (Path(str(package["manifest_path"])).parent / "static").resolve()
    if not static_dir.is_dir():
        abort(404)
    candidate = (static_dir / filename).resolve()
    if static_dir not in candidate.parents or not candidate.is_file():
        abort(404)
    return send_from_directory(static_dir, filename)


@package_assets.get("/packages/<package_key>/static/<path:filename>")
@login_required
def static_file(package_key: str, filename: str):
    return _serve(package_key, filename)


@package_assets.get("/a/<slug>/packages/<package_key>/static/<path:filename>")
@login_required
def app_static_file(slug: str, package_key: str, filename: str):
    user = current_user()
    connection = get_db()
    row = get_app_by_slug(connection, slug)
    if user is None or row is None:
        abort(404)
    try:
        app_access(connection, row["id"], user["id"], "app.read")
    except ApiError as error:
        abort(error.status)
    if not _package_used_by_app(connection, row["id"], package_key):
        abort(404)
    return _serve(package_key, filename)
