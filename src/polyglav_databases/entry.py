from __future__ import annotations

from polyglav_databases.api import databases_api
from polyglav_databases.indexing import collect_documents
from polyglav_databases.portability import export_handler
from polyglav_databases.revisions import record_revision_handler
from polyglav_databases.targets import COMMENT_TARGET, record_comment_target
from polyglav_databases.tools import database_tools
from polyglav_databases.trash import (
    DATABASE_ENTITY,
    RECORD_ENTITY,
    database_trash_handler,
    record_trash_handler,
)
from polyglav_databases.uninstall import uninstall_handler


def register(context) -> None:
    context.add_blueprint(databases_api)
    context.add_comment_target(record_comment_target(), key=COMMENT_TARGET)
    context.add_revision_handler(record_revision_handler(), key=RECORD_ENTITY)
    context.add_trash_handler(record_trash_handler(), key=RECORD_ENTITY)
    context.add_trash_handler(database_trash_handler(), key=DATABASE_ENTITY)
    context.add_search_indexer(
        {"key": "databases.documents", "collect": collect_documents},
        key="databases.documents",
    )
    for tool in database_tools():
        context.add_tool(tool, key=tool["key"])
    context.add_export_handler(export_handler(), key="databases.data")
    context.add_uninstall_handler(uninstall_handler(), key="databases.cleanup")
