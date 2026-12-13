from __future__ import annotations

from flask import Blueprint, Response, g

from ..auth import app_required
from ..db import get_db
from ..extensions.dependencies import app_package_report
from .responses import success

app_packages_api = Blueprint("app_packages_api", __name__)


@app_packages_api.get("/api/v1/apps/<app_id>/packages")
@app_required("app.read")
def app_packages(app_id: str) -> tuple[Response, int]:
    return success(app_package_report(get_db(), app_id))
