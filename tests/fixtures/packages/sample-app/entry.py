from __future__ import annotations

from flask import Blueprint

app_bp = Blueprint("sample_app_routes", __name__)


@app_bp.get("/sample-app/ping")
def ping():
    return {"app": "sample-app", "ok": True}


def register(context):
    context.add_blueprint(app_bp)
    context.add_tool({"key": "sample.app_tool"})
    context.add_slot(
        "sample_app_panel",
        lambda values: "Sample app panel",
        key="sample-app.panel",
    )
