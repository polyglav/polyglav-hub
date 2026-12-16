from __future__ import annotations

from pathlib import Path

from flask import render_template
from polyglav_pages_app.web import pages_app_web


def _landing(context):
    app_data = context.get("app") or {}
    from polyglav_hub.db import get_db

    page_count = 0
    if app_data.get("id"):
        try:
            page_count = int(
                get_db().execute(
                    "SELECT COUNT(*) FROM pages WHERE app_id = ? AND deleted_at IS NULL",
                    (app_data["id"],),
                ).fetchone()[0]
            )
        except Exception:  # noqa: BLE001 - landing remains usable if pages table is unavailable
            page_count = 0
    return render_template(
        "pages_app/landing.html",
        slug=str(app_data.get("slug") or ""),
        page_count=page_count,
    )


def register(context) -> None:
    context.add_blueprint(pages_app_web)
    context.add_template_namespace("pages_app", Path(__file__).parent / "templates")
    context.add_slot("app_landing", _landing, key="pages-app.landing")
