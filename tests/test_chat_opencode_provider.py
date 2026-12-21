from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

pytest.importorskip("polyglav.embed")
pytest.importorskip("polyglav.providers.registry")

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
