from __future__ import annotations

from polyglav_databases.api import databases_api
from polyglav_databases.revisions import record_revision_handler
from polyglav_databases.targets import COMMENT_TARGET, record_comment_target
from polyglav_databases.trash import (
    DATABASE_ENTITY,
    RECORD_ENTITY,
    database_trash_handler,
    record_trash_handler,
)


def register(context) -> None:
    context.add_blueprint(databases_api)
    context.add_comment_target(record_comment_target(), key=COMMENT_TARGET)
    context.add_revision_handler(record_revision_handler(), key=RECORD_ENTITY)
    context.add_trash_handler(record_trash_handler(), key=RECORD_ENTITY)
    context.add_trash_handler(database_trash_handler(), key=DATABASE_ENTITY)
