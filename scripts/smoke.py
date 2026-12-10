from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from polyglav_hub import __version__


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_json(url: str, timeout: float = 15.0) -> tuple[int, dict[str, Any]]:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            last_error = error
            time.sleep(0.1)
    raise RuntimeError(f"Timed out waiting for {url}: {last_error}")


def run_checked(command: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, env=env, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        print(result.stdout)
        print(result.stderr, file=sys.stderr)
        raise RuntimeError(f"Command failed: {' '.join(command)}")
    return result


def run_smoke() -> int:
    with tempfile.TemporaryDirectory(prefix="polyglav-hub-smoke-") as temporary:
        root = Path(temporary)
        data_dir = root / "data"
        data_dir.mkdir()
        database = data_dir / "hub.sqlite3"
        empty_config = root / "empty.toml"
        empty_config.write_text("# smoke configuration\n", encoding="utf-8")

        env = os.environ.copy()
        env["POLYGLAV_HUB_CONFIG"] = str(empty_config)
        env["POLYGLAV_HUB_DATA_DIR"] = str(data_dir)
        env["POLYGLAV_HUB_DATABASE"] = str(database)
        env["POLYGLAV_HUB_SECRET_KEY"] = "smoke-secret"
        env["POLYGLAV_HUB_LOG_LEVEL"] = "WARNING"

        migration = run_checked(
            [sys.executable, "-m", "polyglav_hub", "db", "upgrade"],
            env,
        )
        if "Applied 1 migration(s)" not in migration.stdout:
            raise RuntimeError("Database migration did not report applied migration")
        print("PASS database migration")

        status = run_checked(
            [sys.executable, "-m", "polyglav_hub", "db", "status"],
            env,
        )
        if "Pending: 0" not in status.stdout:
            raise RuntimeError("Database status did not report current migrations")
        print("PASS migration status")

        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        log_file = (data_dir / "server.log").open("w", encoding="utf-8")
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "polyglav_hub",
                "serve",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            env=env,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            code, payload = wait_for_json(f"{base_url}/healthz")
            if code != 200 or payload != {"status": "ok", "version": __version__}:
                raise RuntimeError(f"Health check failed: {code} {payload}")
            print("PASS health check")

            code, payload = wait_for_json(f"{base_url}/readyz")
            if code != 200 or payload.get("status") != "ready":
                raise RuntimeError(f"Readiness check failed: {code} {payload}")
            print("PASS readiness check")

            request = urllib.request.Request(
                f"{base_url}/api/v1/meta",
                headers={"X-Request-ID": "smoke-request-id"},
            )
            with urllib.request.urlopen(request, timeout=5.0) as response:
                payload = json.loads(response.read().decode("utf-8"))
                if response.headers.get("X-Request-ID") != "smoke-request-id":
                    raise RuntimeError("Request id was not echoed")
            if payload.get("data", {}).get("name") != "polyglav-hub":
                raise RuntimeError("API meta check failed")
            if payload.get("meta", {}).get("request_id") != "smoke-request-id":
                raise RuntimeError("Missing API request id")
            print("PASS API envelope")
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
            log_file.close()
    print("Smoke passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_smoke())
