from __future__ import annotations

from polyglav_pages.api import pages_api


def register(context) -> None:
    context.add_blueprint(pages_api)
