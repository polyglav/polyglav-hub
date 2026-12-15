from __future__ import annotations

from pathlib import Path

from polyglav_blocks.api import blocks_api
from polyglav_blocks.services import BUILTIN_TYPES, LABELS
from polyglav_blocks.uninstall import uninstall_handler


def register(context) -> None:
    context.add_blueprint(blocks_api)
    context.add_template_namespace("blocks", Path(__file__).parent / "templates")
    context.add_uninstall_handler(uninstall_handler(), key="blocks.cleanup")
    for position, block_type in enumerate(BUILTIN_TYPES):
        context.add_block_type(
            {
                "key": block_type,
                "label": LABELS[block_type],
                "position": position,
                "builtin": True,
            },
            key=block_type,
        )
