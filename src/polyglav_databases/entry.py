from __future__ import annotations

from polyglav_databases.api import databases_api
from polyglav_databases.revisions import record_revision_handler
from polyglav_databases.targets import COMMENT_TARGET, record_comment_target


def register(context) -> None:
    context.add_blueprint(databases_api)
    context.add_comment_target(record_comment_target(), key=COMMENT_TARGET)
    context.add_revision_handler(record_revision_handler(), key=RECORD_ENTITY)
