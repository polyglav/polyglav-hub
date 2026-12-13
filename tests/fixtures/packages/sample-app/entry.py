from __future__ import annotations

from flask import Blueprint

app_bp = Blueprint("sample_app_routes", __name__)


@app_bp.get("/a/<slug>/sample-app/ping")
def ping(slug):
    return {"app": "sample-app", "slug": slug, "ok": True}


def register(context):
    context.add_blueprint(app_bp)
    context.add_tool({"key": "sample.app_tool"})
    context.add_slot(
        "sample_app_panel",
        lambda values: "Sample app panel",
        key="sample-app.panel",
    )
    context.add_slot(
        "app_landing",
        lambda values: "Sample app landing",
        key="sample-app.landing",
    )
