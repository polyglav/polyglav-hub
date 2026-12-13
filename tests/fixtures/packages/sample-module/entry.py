from __future__ import annotations

from flask import Blueprint
from markupsafe import Markup

module_bp = Blueprint("sample_module_routes", __name__)


@module_bp.get("/sample-module/ping")
def ping():
    return {"module": "sample", "ok": True}


def register(context):
    context.add_blueprint(module_bp)
    context.add_comment_target({"key": "sample.comment"})
    context.add_tool({"key": "sample.tool"})
    context.add_component(
        "sample_widget",
        lambda values: Markup(f"<span>{values.get('label', '')}</span>"),
    )
    context.add_slot(
        "app_nav",
        lambda values: Markup("<span>Sample module slot</span>"),
        key="sample.nav",
    )
