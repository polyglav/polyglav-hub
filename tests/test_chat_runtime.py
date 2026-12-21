from __future__ import annotations

import re
import time

from polyglav_chat import runtime
from polyglav_chat.events import make_event


def test_turn_events_and_cancel() -> None:
    def fake_runner(record, prompt, profile, context):
        yield {"type": "token", "text": "hel"}
        yield {"type": "token", "text": "lo"}
        yield {"type": "turn.finished", "status": "done"}

    turn = runtime.start_turn(
        prompt="hi", scope="app", context_app_id="app-1", runner=fake_runner
    )
    events, closed = turn.wait_events(0, timeout=3)
    assert closed
    assert [e["type"] for e in events] == [
        "turn.started", "token", "token", "turn.finished"
    ]
    assert events[1]["seq"] < events[2]["seq"]
    assert turn.content == "hello"
    assert turn.status == "done"
    assert events[-1]["turn_id"] == turn.turn_id


def test_permission_decision_and_cancel_fail_closed() -> None:
    def fake_runner(record, prompt, profile, context):
        result = record.request_decision(
            make_event(
                "permission.requested",
                request_id="req-1",
                kind="permission",
                name="pages.update",
                label="Allow update?",
            ),
            timeout=3,
        )
        yield {"type": "token", "text": result.get("decision", "deny")}
        yield {"type": "turn.finished", "status": "done"}

    turn = runtime.start_turn(
        prompt="update", scope="app", context_app_id="app-1", runner=fake_runner
    )
    deadline = time.time() + 3
    request_id = None
    while time.time() < deadline:
        events, _ = turn.wait_events(0, timeout=0.1)
        found = [e for e in events if e["type"] == "permission.requested"]
        if found:
            request_id = found[0]["request_id"]
            break
    assert request_id == "req-1"
    assert turn.resolve_decision(request_id, "allow")
    deadline = time.time() + 3
    while time.time() < deadline and not turn.closed:
        turn.wait_events(0, timeout=0.05)
    events, closed = turn.wait_events(0, timeout=0.1)
    assert turn.closed and turn.content == "allow"
    assert any(e["type"] == "permission.resolved" and e["decision"] == "allow" for e in events)

    def slow_runner(record, prompt, profile, context):
        yield {"type": "token", "text": "a"}
        record.cancel_event.wait(3)
        yield {"type": "token", "text": "b"}

    slow = runtime.start_turn(
        prompt="slow", scope="web", context_app_id=None, runner=slow_runner
    )
    slow.wait_events(0, timeout=1)
    assert slow.cancel() is True
    events, closed = slow.wait_events(0, timeout=1)
    assert closed and slow.status == "cancelled"
    assert any(e["type"] == "turn.cancelled" for e in events)


def test_embedded_runner_requires_profile() -> None:
    turn = runtime.start_turn(prompt="hi", scope="web", context_app_id=None)
    events, closed = turn.wait_events(0, timeout=3)
    assert closed
    assert any(e["type"] == "error" and e["code"] == "provider_not_configured" for e in events)


def test_polyglav_session_name_is_coded_and_stable() -> None:
    name = runtime.polyglav_session_name("user-1", "app-1", "app", "session-1")
    assert re.fullmatch(r"ses_\d{8}_\d{6}_[0-9a-z]{6}", name)
    assert name == runtime.polyglav_session_name("user-1", "app-1", "app", "session-1")
    assert name != runtime.polyglav_session_name("user-2", "app-1", "app", "session-1")
    assert name != runtime.polyglav_session_name("user-1", "app-2", "app", "session-1")
    assert name != runtime.polyglav_session_name("user-1", "app-1", "app", "session-2")
    assistant = runtime.polyglav_session_name("user-1", "app-1", "app")
    assert assistant == runtime.polyglav_session_name("user-1", "app-1", "app")
    assert assistant != runtime.polyglav_session_name("user-1", "app-1", "web")
    assert assistant != runtime.polyglav_session_name(
        "user-1", "app-1", "app", "session-1"
    )
