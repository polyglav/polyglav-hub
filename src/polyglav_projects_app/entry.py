from __future__ import annotations

from polyglav_projects_app.api import projects_api


def register(context) -> None:
    """Register Projects contributions with the hub runtime."""
    context.add_blueprint(projects_api)
