from __future__ import annotations

from pathlib import Path

from polyglav_chat.api import chat_api


def register(context) -> None:
    context.add_blueprint(chat_api)
    context.add_template_namespace("polyglav_chat", Path(__file__).parent / "templates")
