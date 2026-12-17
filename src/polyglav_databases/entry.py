from __future__ import annotations

from polyglav_databases.api import databases_api


def register(context) -> None:
    context.add_blueprint(databases_api)
