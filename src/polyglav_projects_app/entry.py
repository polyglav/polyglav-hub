from __future__ import annotations

from pathlib import Path

from polyglav_projects_app import indexing
from polyglav_projects_app.api import projects_api
from polyglav_projects_app.portability import HANDLER as EXPORT_HANDLER
from polyglav_projects_app.targets import TARGETS
from polyglav_projects_app.tools import project_tools
from polyglav_projects_app.trash import HANDLER as TRASH_HANDLER
from polyglav_projects_app.web import head, landing, projects_web, sidebar


def register(context) -> None:
    """Register Projects contributions with the hub runtime."""
    context.add_blueprint(projects_api)
    context.add_blueprint(projects_web)
    context.add_template_namespace("projects_app", Path(__file__).parent / "templates")
    context.add_slot("app_landing", landing, key="projects-app.landing")
    context.add_slot("app_sidebar", sidebar, key="projects-app.sidebar")
    context.add_slot("app_head", head, key="projects-app.head")
    for target in TARGETS:
        context.add_comment_target(target)
    context.add_search_indexer(
        {"key": "projects.documents", "collect": indexing.collect},
        key="projects.documents",
    )
    context.add_trash_handler(TRASH_HANDLER, key="projects-app.trash")
    context.add_export_handler(EXPORT_HANDLER, key="projects-app.portability")
    for tool in project_tools():
        context.add_tool(tool, key=tool["key"])
