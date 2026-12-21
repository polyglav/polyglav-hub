from __future__ import annotations

import hashlib
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Iterator

from polyglav_hub.domain.clock import new_id, now_iso

from .events import make_event, normalize_polyglav_event

TURN_LOCK = threading.Lock()
TURNS: dict[str, "TurnRecord"] = {}
_RUNNER_FACTORY: Callable[..., Callable[..., Iterator[dict[str, Any]]]] | None = None


class TurnRecord:
    def __init__(
        self,
        turn_id: str,
        *,
        scope: str,
        context_app_id: str | None,
        owner_app_id: str | None = None,
        user_id: str = "",
        session_id: str | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        on_finished: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.turn_id = turn_id
        self.scope = scope
        self.context_app_id = context_app_id
        self.owner_app_id = owner_app_id
        self.user_id = user_id
        self.session_id = session_id
        self.on_event = on_event
        self.on_finished = on_finished
        self.events: list[dict[str, Any]] = []
        self._seq = 0
        self._cond = threading.Condition()
        self._closed = False
        self.status = "running"
        self.content = ""
        self.thinking = ""
        self.tools: list[dict[str, Any]] = []
        self.usage: dict[str, Any] = {}
        self.cost = 0.0
        self.error = ""
        self.cancel_event = threading.Event()
        self._cancel_hooks: list[Callable[[], Any]] = []
        self._decisions: dict[str, dict[str, Any]] = {}

    @property
    def closed(self) -> bool:
        with self._cond:
            return self._closed

    def add_cancel_hook(self, hook: Callable[[], Any]) -> None:
        self._cancel_hooks.append(hook)
        if self.cancel_event.is_set():
            try:
                hook()
            except Exception:
                pass

    def push(self, event: dict[str, Any]) -> None:
        if event.get("type") not in {
            "turn.started", "token", "thinking", "tool.started", "tool.updated",
            "tool.finished", "permission.requested", "permission.resolved",
            "status", "usage", "footer", "error", "turn.cancelled", "turn.finished",
        }:
            normalized = normalize_polyglav_event(event)
            if normalized is None:
                return
            event = normalized
        finished = event.get("type") == "turn.finished"
        with self._cond:
            if self._closed and not finished:
                return
            self._seq += 1
            item = {
                **event,
                "id": event.get("id") or new_id(),
                "turn_id": self.turn_id,
                "seq": self._seq,
                "ts": event.get("ts") or now_iso(),
            }
            self.events.append(item)
            kind = item["type"]
            if kind == "token":
                self.content += str(item.get("text") or "")
            elif kind == "thinking":
                self.thinking += str(item.get("text") or "")
            elif kind == "tool.started":
                self.tools.append(dict(item))
            elif kind == "usage":
                self.usage = dict(item.get("usage") or {})
                self.cost = float(item.get("cost") or self.cost)
            elif kind == "error":
                self.error = str(item.get("message") or "")
            elif kind == "turn.finished":
                self.status = str(item.get("status") or "done")
                self.usage = dict(item.get("usage") or self.usage)
                self.cost = float(item.get("cost") or self.cost)
                self._closed = True
            self._cond.notify_all()
        if self.on_event is not None:
            try:
                self.on_event(item)
            except Exception:
                pass
        if finished:
            self._resolve_pending({"decision": "deny", "answer": ""})
            if self.on_finished is not None:
                try:
                    self.on_finished(self)
                except Exception:
                    pass

    def finish(self, status: str = "done", **extra: Any) -> None:
        if self.closed:
            return
        self.push(
            make_event(
                "turn.finished",
                status=status,
                usage=extra.get("usage", self.usage),
                cost=extra.get("cost", self.cost),
                error=extra.get("error", self.error),
            )
        )

    def wait_events(self, after: int = 0, timeout: float | None = None) -> tuple[list[dict[str, Any]], bool]:
        with self._cond:
            if timeout is not None:
                self._cond.wait_for(
                    lambda: self._closed or any(int(e["seq"]) > after for e in self.events),
                    timeout,
                )
            return [e for e in self.events if int(e["seq"]) > after], self._closed

    def stream(self, after: int = 0, heartbeat: float = 0.0) -> Iterator[dict[str, Any]]:
        last = int(after or 0)
        while True:
            events, closed = self.wait_events(last, timeout=heartbeat if heartbeat > 0 else None)
            if events:
                for event in events:
                    last = int(event["seq"])
                    yield event
                continue
            if closed:
                return
            if heartbeat > 0:
                yield {"type": "heartbeat"}

    def cancel(self) -> bool:
        if self.closed:
            return False
        self.cancel_event.set()
        for hook in list(self._cancel_hooks):
            try:
                hook()
            except Exception:
                pass
        self._resolve_pending({"decision": "deny", "answer": ""})
        if not self.closed:
            self.push(make_event("turn.cancelled"))
            self.finish("cancelled")
        return True

    def request_decision(self, event: dict[str, Any], timeout: float = 120.0) -> dict[str, Any]:
        request_id = str(event.get("request_id") or new_id())
        event = {**event, "request_id": request_id}
        done = threading.Event()
        entry: dict[str, Any] = {"event": event, "done": done, "result": None}
        with self._cond:
            self._decisions[request_id] = entry
        self.push(event)
        done.wait(timeout if timeout > 0 else None)
        with self._cond:
            self._decisions.pop(request_id, None)
        result = entry.get("result")
        if isinstance(result, dict):
            return result
        return {"decision": "deny", "answer": ""}

    def resolve_decision(self, request_id: str, decision: str, answer: str | None = None) -> bool:
        with self._cond:
            entry = self._decisions.get(request_id)
            if entry is None:
                return False
            if entry["event"].get("kind") == "ask":
                if decision not in {"answer", "deny"}:
                    return False
                result = {"decision": decision, "answer": answer or ""}
            else:
                if decision not in {"allow", "deny"}:
                    return False
                result = {"decision": decision, "answer": answer or ""}
            entry["result"] = result
        self.push(
            make_event(
                "permission.resolved",
                request_id=request_id,
                decision=decision,
            )
        )
        entry["done"].set()
        return True

    def _resolve_pending(self, result: dict[str, Any]) -> None:
        with self._cond:
            entries = list(self._decisions.values())
        for entry in entries:
            if entry.get("result") is None:
                entry["result"] = result
                entry["done"].set()


def get_turn(turn_id: str) -> TurnRecord | None:
    with TURN_LOCK:
        return TURNS.get(str(turn_id or ""))


def set_runner_factory(factory: Callable[..., Callable[..., Iterator[dict[str, Any]]]] | None) -> None:
    global _RUNNER_FACTORY
    _RUNNER_FACTORY = factory


def start_turn(
    *,
    turn_id: str | None = None,
    prompt: str,
    scope: str,
    context_app_id: str | None,
    owner_app_id: str | None = None,
    user_id: str = "",
    session_id: str | None = None,
    profile: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
    runner: Callable[..., Iterator[dict[str, Any]]] | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    on_finished: Callable[[dict[str, Any]], None] | None = None,
) -> TurnRecord:
    turn_id = str(turn_id or new_id())
    record = TurnRecord(
        turn_id,
        scope=scope,
        context_app_id=context_app_id,
        owner_app_id=owner_app_id,
        user_id=user_id,
        session_id=session_id,
        on_event=on_event,
        on_finished=on_finished,
    )
    with TURN_LOCK:
        TURNS[turn_id] = record
    run = runner or (_RUNNER_FACTORY or run_embedded)
    profile_data = dict(profile or {})
    context = dict(extra or {})

    def worker() -> None:
        record.push(make_event("turn.started", scope=scope, context_app_id=context_app_id))
        saw_finished = False
        try:
            for item in run(record, prompt, profile_data, context):
                if record.closed:
                    break
                if item.get("type") == "turn.finished":
                    saw_finished = True
                record.push(item)
            if not record.closed:
                status = "error" if record.error else "done"
                record.finish(status)
        except Exception as error:  # noqa: BLE001 - report turn failure as an event
            if not record.closed:
                record.push(
                    make_event("error", code="agent_error", message=str(error), retryable=False)
                )
                record.finish("error", error=str(error))
        finally:
            _ = saw_finished

    threading.Thread(target=worker, daemon=True, name=f"chat-turn-{turn_id[:8]}").start()
    return record


def _scope_prompt(scope: str, context: dict[str, Any], base_prompt: str) -> str:
    lines = [str(base_prompt or "").strip()]
    if scope == "app":
        label = str(context.get("app_name") or context.get("app_slug") or "current app")
        lines.append(
            f"You are answering inside the {label} app. Use only this app's context and tools. "
            "Do not access other apps."
        )
    elif scope == "web":
        lines.append(
            "You have web-only scope. Do not access hub or app data, tools, or files. "
            "Answer from general knowledge and web search results only."
        )
    elif scope == "none":
        lines.append(
            "You have no app or web context. Answer only from your general knowledge. "
            "Do not access apps, tools, files, or web search."
        )
    else:
        lines.append(
            "You have global hub scope. You may use apps the current user can access, "
            "always respecting their permissions."
        )
    return "\n\n".join(line for line in lines if line)


def polyglav_session_name(
    user_id: str,
    owner: str,
    scope: str,
    session_id: str | None = None,
) -> str:
    seed = ":".join(
        [
            str(user_id or "user"),
            str(owner or "global"),
            str(session_id or f"scope:{scope}"),
        ]
    )
    digest = hashlib.blake2b(seed.encode("utf-8"), digest_size=8).digest()
    number = int.from_bytes(digest, "big")
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyz"
    chars: list[str] = []
    for _ in range(6):
        number, remainder = divmod(number, 36)
        chars.append(alphabet[remainder])
    code = "".join(reversed(chars)).rjust(6, "0")
    # Polyglav parses the provider session id from coded names and rebinds the
    # provider after loading a session. Keep the timestamp synthetic but stable
    # and derive the suffix from Hub identity so every turn reuses one session.
    return f"ses_20260101_000000_{code}"


def run_embedded(
    record: TurnRecord,
    prompt: str,
    profile: dict[str, Any],
    context: dict[str, Any],
) -> Iterator[dict[str, Any]]:
    provider = str(profile.get("provider") or "").strip()
    model = str(profile.get("model") or "").strip()
    if not provider or not model:
        yield make_event(
            "error",
            code="provider_not_configured",
            message="Configure a provider and model in Polyglav settings.",
            retryable=False,
        )
        yield make_event("turn.finished", status="error")
        return
def build_embedded_runtime(
    data_dir: Any,
    owner: str,
    profile: dict[str, Any],
    scope: str,
    context: dict[str, Any],
):
    from polyglav.config import Config
    from polyglav.embed import Runtime
    from polyglav.providers.registry import ProviderRegistry
    from polyglav.ui import NullUI
    from polyglav.workspace import Workspace

    from .services import ensure_provider_plugin, normalize_model_name

    provider = str(profile.get("provider") or "").strip()
    model = normalize_model_name(provider, profile.get("model"))
    root = Path(str(data_dir)).resolve() / "agents" / owner
    global_dir = Path(str(data_dir)).resolve() / "secrets" / "apps" / owner
    root.mkdir(parents=True, exist_ok=True)
    global_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(global_dir, 0o700)
    except OSError:
        pass
    base_url = (
        str(profile.get("base_url") or "").strip()
        if provider == "openai-compatible"
        else ""
    )
    api_key = ""
    try:
        registry = ProviderRegistry(global_dir=global_dir)
        api_key = registry.api_key_for(provider)
        registry.put(provider, base_url=base_url, api_key=api_key)
    except Exception:
        api_key = ""
    cfg = Config(path=str(root), global_dir=str(global_dir))
    ensure_provider_plugin(cfg, provider)
    model_ref = f"{provider}/{model}" if provider and model else model
    cfg.apply("model", model_ref)
    cfg.apply("mode", str(profile.get("mode") or "read"))
    cfg.apply("system_prompt", _scope_prompt(scope, context, profile.get("system_prompt") or ""))
    cfg.apply("temperature", float(profile.get("temperature", 0.7)))
    cfg.apply("max_tokens", int(profile.get("max_tokens", 8192)))
    cfg.apply("reasoning", str(profile.get("reasoning") or "auto"))
    cfg.apply("tool_calling", True)
    cfg.apply("stream_retry_delay", 0)
    if scope == "none":
        cfg.apply("tools.allow", ["__no_tools__"])
        cfg.apply(
            "tool_permission",
            {
                "read": "deny",
                "list": "deny",
                "bash": "deny",
                "edit": "deny",
                "vcs": "deny",
                "call": "deny",
                "delegate": "deny",
                "catalog": "deny",
                "mcp": "deny",
                "ask": "deny",
                "web": "deny",
            },
        )
    elif scope == "web":
        cfg.apply("tools.allow", ["web_search", "web_fetch"])
        cfg.apply(
            "tool_permission",
            {
                "read": "deny",
                "list": "deny",
                "bash": "deny",
                "edit": "deny",
                "vcs": "deny",
                "call": "deny",
                "delegate": "deny",
                "catalog": "deny",
                "mcp": "deny",
                "ask": "deny",
                "web": "allow",
            },
        )
    else:
        web_allowed = "allow" if profile.get("web_search") else "deny"
        cfg.apply(
            "tool_permission",
            {
                "read": "deny",
                "list": "deny",
                "bash": "deny",
                "edit": "deny",
                "vcs": "deny",
                "call": "deny",
                "delegate": "allow" if profile.get("handoffs_enabled") else "deny",
                "catalog": str(profile.get("catalog_permission") or "ask"),
                "mcp": "deny",
                "ask": "allow" if profile.get("handoffs_enabled") else "deny",
                "web": web_allowed,
            },
        )
    workspace = Workspace(
        id=owner,
        root=root,
        global_dir=global_dir,
        plugin_roots=[],
    )
    return Runtime.open(
        path=str(root),
        config=cfg,
        workspace=workspace,
        ui=NullUI(),
        approve_models=True,
    )


def run_embedded(
    record: TurnRecord,
    prompt: str,
    profile: dict[str, Any],
    context: dict[str, Any],
) -> Iterator[dict[str, Any]]:
    provider = str(profile.get("provider") or "").strip()
    model = str(profile.get("model") or "").strip()
    if not provider or not model:
        yield make_event(
            "error",
            code="provider_not_configured",
            message="Configure a provider and model in Polyglav settings.",
            retryable=False,
        )
        yield make_event("turn.finished", status="error")
        return
    data_dir = Path(str(context.get("data_dir") or "data")).resolve()
    owner = str(record.owner_app_id or record.context_app_id or "global")
    try:
        runtime = build_embedded_runtime(
            data_dir, owner, profile, record.scope, context
        )
        engine = runtime.default_engine()
        provider_obj = getattr(engine, "provider", None)
        if provider in {"opencode", "opencode-go"} and (
            provider_obj is None
            or not str(getattr(provider_obj, "session_id", "") or "").strip()
            or "OpenCode" not in provider_obj.__class__.__name__
        ):
            runtime.close()
            yield make_event(
                "error",
                code="provider_plugin_unavailable",
                message=(
                    "Polyglav OpenCode provider plugin is unavailable. "
                    "Enable the Polyglav OpenCode plugin and retry."
                ),
                retryable=False,
            )
            yield make_event("turn.finished", status="error")
            return
    except Exception as error:  # noqa: BLE001
        yield make_event(
            "error",
            code="runtime_unavailable",
            message=f"Polyglav embedded runtime is unavailable: {error}",
            retryable=False,
        )
        yield make_event("turn.finished", status="error")
        return

    def decision_handler(event: dict[str, Any]) -> dict[str, Any]:
        normalized = normalize_polyglav_event(event)
        if normalized is None or normalized.get("type") != "permission.requested":
            return {"decision": "deny", "answer": ""}
        result = record.request_decision(normalized)
        if event.get("type") == "ask.request":
            answer = str(result.get("answer") or "")
            if result.get("decision") == "answer":
                return {"decision": "answer", "answer": answer}
            return {"decision": "deny", "answer": ""}
        return {"decision": "allow" if result.get("decision") == "allow" else "deny"}

    runtime.set_decision_handler(decision_handler, timeout=120.0)
    session_name = polyglav_session_name(
        record.user_id,
        owner,
        record.scope,
        record.session_id,
    )
    handle = runtime.chat(prompt, session=session_name, origin="hub")
    record.add_cancel_hook(lambda: runtime.cancel(handle.turn_id))
    countdown = 0
    try:
        for raw in handle.events():
            event = normalize_polyglav_event(raw)
            if event is None:
                continue
            if event["type"] == "turn.finished":
                yield event
                return
            yield event
    finally:
        try:
            runtime.close()
        except Exception:
            countdown += 1
