from __future__ import annotations

from polyglav_blocks.services import BUILTIN_TYPES, LABELS


def register(context) -> None:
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
