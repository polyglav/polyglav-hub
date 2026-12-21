from __future__ import annotations

from pathlib import Path

from polyglav_chat.events import EVENT_TYPES, make_event, normalize_polyglav_event
from polyglav_chat import MANIFEST
from polyglav_hub.extensions.manifest import load_package_manifest


def test_chat_manifest_and_event_schema() -> None:
    manifest = load_package_manifest(MANIFEST)
    assert manifest["key"] == "chat"
    assert manifest["modules"][0]["key"] == "chat"
    event = make_event("token", text="hi")
    assert event["type"] == "token" and event["id"] and event["ts"]
    mapped = normalize_polyglav_event({"type": "text.delta", "text": "hello"})
    assert mapped is not None and mapped["type"] == "token" and mapped["text"] == "hello"
    end = normalize_polyglav_event({"type": "turn.end", "status": "done", "cost": 1.2})
    assert end is not None and end["type"] == "turn.finished"
    assert set(EVENT_TYPES) >= {"token", "turn.started", "permission.requested", "turn.finished"}
