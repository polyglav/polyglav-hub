from __future__ import annotations

from polyglav_pages.api import pages_api
from polyglav_pages.links import page_container_handler, validate_page_link
from polyglav_pages.targets import block_target_handler, page_target_handler
from polyglav_pages.revisions import page_revision_handler
from polyglav_pages.trash import page_trash_handler
from polyglav_pages.indexing import collect_documents
from polyglav_pages.tools import page_tools
from polyglav_pages.portability import export_handler, uninstall_handler


def register(context) -> None:
    context.add_blueprint(pages_api)
    context.add_block_container(page_container_handler(), key="pages.page")
    context.add_revision_handler(page_revision_handler(), key="pages.page")
    context.add_trash_handler(page_trash_handler(), key="pages.page")
    context.add_search_indexer(
        {"key": "pages.pages", "collect": collect_documents}, key="pages.pages"
    )
    context.add_export_handler(export_handler(), key="pages.data")
    context.add_uninstall_handler(uninstall_handler(), key="pages.cleanup")
    for tool in page_tools():
        context.add_tool(tool, key=tool["key"])
    context.add_comment_target(page_target_handler(), key="pages.page")
    context.add_comment_target(block_target_handler(), key="pages.block")
    context.add_block_type(
        {
            "key": "page_link",
            "label": "Page link",
            "position": 20,
            "validate": validate_page_link,
        },
        key="page_link",
    )
