from __future__ import annotations

from polyglav_pages.api import pages_api
from polyglav_pages.links import page_container_handler, validate_page_link


def register(context) -> None:
    context.add_blueprint(pages_api)
    context.add_block_container(page_container_handler(), key="pages.page")
    context.add_block_type(
        {
            "key": "page_link",
            "label": "Page link",
            "position": 20,
            "validate": validate_page_link,
        },
        key="page_link",
    )
