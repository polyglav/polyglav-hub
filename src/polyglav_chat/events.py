from __future__ import annotations

from typing import Any

from polyglav_hub.domain.clock import new_id, now_iso

EVENT_TYPES = (
    "turn.started",
    "token",
    "thinking",
    "tool.started",
    "tool.updated",
    "tool.finished",
    "permission.requested",
    "permission.resolved",
    "status",
    "usage",
    "footer",
    "error",
    "turn.cancelled",
    "turn.finished",
)

POLYGLav_EVENT_MAP = {
    "turn.start": "turn.started",
    "text.delta": "token",
    "thinking.delta": "thinking",
    "tool.start": "tool.started",
    "tool.progress": "tool.updated",
    "tool.end": "tool.finished",
    "permission.request": "permission.requested",
    "ask.request": "permission.requested",
    "usage": "usage",
    "round.end": "usage",
    "turn.end": "turn.finished",
    "error": "error",
}


def make_event(event_type: str, **payload: Any) -> dict[str, Any]:
    if event_type not in EVENT_TYPES:
        raise ValueError(f"Unknown chat event type: {event_type}")
    event = {
        "id": new_id(),
        "type": event_type,
        "ts": now_iso(),
    }
    event.update(payload)
    return event


def normalize_polyglav_event(event: dict[str, Any]) -> dict[str, Any] | None:
    raw_type = str(event.get("type") or "")
    mapped = POLYGLav_EVENT_MAP.get(raw_type)
    if mapped is None:
        return None
    if mapped == "token":
        return make_event("token", text=str(event.get("text") or event.get("content") or ""))
    if mapped == "thinking":
        return make_event("thinking", text=str(event.get("text") or event.get("content") or ""))
    if mapped == "tool.started":
        return make_event(
            "tool.started",
            call_id=str(event.get("part") or event.get("call_id") or ""),
            name=str(event.get("name") or ""),
            arguments=event.get("arguments") or {},
        )
    if mapped == "tool.updated":
        return make_event(
            "tool.updated",
            call_id=str(event.get("part") or ""),
            name=str(event.get("name") or ""),
            status=str(event.get("status") or event.get("chars") or ""),
        )
    if mapped == "tool.finished":
        return make_event(
            "tool.finished",
            call_id=str(event.get("part") or event.get("call_id") or ""),
            name=str(event.get("name") or ""),
            status="error" if event.get("is_error") else "done",
            output=str(event.get("output") or "")[:4000],
        )
    if mapped == "permission.requested":
        return make_event(
            "permission.requested",
            request_id=str(event.get("request_id") or ""),
            kind="ask" if raw_type == "ask.request" else "permission",
            name=str(event.get("name") or ""),
            label=str(event.get("label") or event.get("question") or ""),
            question=str(event.get("question") or event.get("label") or ""),
        )
    if mapped == "usage":
        return make_event(
            "usage",
            usage=event.get("usage") or {},
            cost=float(event.get("cost") or 0),
            input_tokens=event.get("input_tokens"),
            output_tokens=event.get("completion_tokens"),
        )
    if mapped == "turn.finished":
        return make_event(
            "turn.finished",
            status=str(event.get("status") or "done"),
            usage=event.get("usage") or {},
            cost=float(event.get("cost") or 0),
        )
    if mapped == "error":
        return make_event(
            "error",
            code=str(event.get("code") or "agent_error"),
            message=str(event.get("message") or "Agent turn failed"),
            retryable=False,
        )
    if mapped == "turn.started":
        return make_event("turn.started", origin=str(event.get("origin") or "hub"))
    return make_event(mapped)
