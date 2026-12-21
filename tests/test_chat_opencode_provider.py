from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

pytest.importorskip("polyglav.embed")
pytest.importorskip("polyglav.providers.registry")

from polyglav_chat import runtime as chat_runtime
from polyglav_chat.runtime import build_embedded_runtime


def test_opencode_go_runtime_uses_plugin_and_session_header(tmp_path: Path) -> None:
    seen: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.update({key.lower(): value for key, value in self.headers.items()})
            body = json.dumps({"data": [{"id": "opencode-go/deepseek-v4-flash"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    runtime = None
    try:
        profile = {
            "provider": "opencode-go",
            "model": "opencode-go/deepseek-v4-flash",
            "base_url": "",
            "mode": "read",
            "temperature": 0.7,
            "max_tokens": 8192,
            "reasoning": "auto",
        }
        runtime = build_embedded_runtime(tmp_path, "app-1", profile, "app", {})
        engine = runtime.default_engine()
        provider = engine.provider
        assert "OpenCode" in provider.__class__.__name__
        assert str(provider.session_id or "").strip()
        provider.base_url = f"http://127.0.0.1:{server.server_port}"
        models = provider.list_models()
        assert models == ["opencode-go/deepseek-v4-flash"]
        assert seen.get("x-opencode-session"), seen
        assert seen.get("user-agent", "").startswith("polyglav/")
    finally:
        if runtime is not None:
            runtime.close()
        server.shutdown()
        server.server_close()


def test_opencode_go_turn_keeps_session_header_after_session_switch(
    tmp_path: Path,
) -> None:
    chat_headers: list[dict[str, str]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            chat_headers.append(
                {key.lower(): value for key, value in self.headers.items()}
            )
            body = (
                b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
                b"data: [DONE]\n\n"
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        from polyglav.providers.registry import ProviderRegistry

        base_url = f"http://127.0.0.1:{server.server_port}"
        secret_dir = tmp_path / "secrets" / "apps" / "app-1"
        ProviderRegistry(global_dir=secret_dir).put(
            "opencode-go", base_url=base_url, api_key="test-key"
        )
        config_dir = tmp_path / "agents" / "app-1" / ".polyglav"
        config_dir.mkdir(parents=True)
        (config_dir / "config.json").write_text(
            json.dumps({"base_url": base_url}), encoding="utf-8"
        )
        profile = {
            "provider": "opencode-go",
            "model": "opencode-go/deepseek-v4-flash",
            "base_url": "",
            "mode": "read",
            "temperature": 0.7,
            "max_tokens": 8192,
            "reasoning": "auto",
        }
        turn = chat_runtime.start_turn(
            prompt="hello",
            scope="app",
            context_app_id="app-1",
            owner_app_id="app-1",
            user_id="user-1",
            session_id="session-1",
            profile=profile,
            extra={"data_dir": str(tmp_path)},
            runner=chat_runtime.run_embedded,
        )
        deadline = time.time() + 10
        while time.time() < deadline and not turn.closed:
            time.sleep(0.02)
        assert turn.closed
        assert not turn.error, turn.error
        assert turn.status == "ok"
        assert turn.content == "hi"
        assert chat_headers
        session_id = chat_runtime.polyglav_session_name(
            "user-1", "app-1", "app", "session-1"
        ).rsplit("_", 1)[-1]
        assert chat_headers[0].get("x-opencode-session") == session_id
    finally:
        server.shutdown()
        server.server_close()
