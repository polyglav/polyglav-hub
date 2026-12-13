from __future__ import annotations

from flask import Blueprint, render_template

from ..db import get_db
from ..extensions.dependencies import app_package_report
from . import web_login_required
from .apps import load_web_app

web_packages = Blueprint("web_packages", __name__)


@web_packages.get("/a/<slug>/packages")
@web_login_required
def packages(slug: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.read")
    report = app_package_report(connection, app_data["id"])
    return render_template(
        "apps/packages.html",
        app=app_data,
        membership=membership,
        report=report,
        active_tab="packages",
    )
