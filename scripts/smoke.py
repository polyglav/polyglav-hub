from __future__ import annotations

import http.cookiejar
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


class Client:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )

    def request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        csrf: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request_headers = {"Content-Type": "application/json"}
        if csrf:
            request_headers["X-CSRF-Token"] = csrf
        if headers:
            request_headers.update(headers)
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=data,
            headers=request_headers,
            method=method,
        )
        try:
            with self.opener.open(request, timeout=10.0) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")
            try:
                return error.code, json.loads(body)
            except json.JSONDecodeError:
                return error.code, {"raw": body}

    def get(self, path: str) -> tuple[int, dict[str, Any]]:
        return self.request("GET", path)

    def post(
        self,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        csrf: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        return self.request("POST", path, payload, csrf=csrf)


def run_checked(command: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, env=env, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        print(result.stdout)
        print(result.stderr, file=sys.stderr)
        raise RuntimeError(f"Command failed: {' '.join(command)}")
    return result


def anonymous_get(
    base_url: str,
    path: str,
    headers: dict[str, str],
) -> tuple[int, dict[str, Any]]:
    request = urllib.request.Request(f"{base_url}{path}", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10.0) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8", errors="replace"))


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
        if "Applied " not in migration.stdout:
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

            client = Client(base_url)
            code, payload = client.get("/api/v1/auth/csrf")
            csrf = payload.get("data", {}).get("csrf_token")
            if code != 200 or not csrf:
                raise RuntimeError(f"CSRF token check failed: {code} {payload}")
            code, payload = client.post(
                "/api/v1/auth/register",
                {
                    "email": "smoke@example.com",
                    "password": "a long smoke password",
                    "display_name": "Smoke User",
                },
                csrf=csrf,
            )
            if code != 201 or not payload.get("data", {}).get("user", {}).get("is_admin"):
                raise RuntimeError(f"Registration failed: {code} {payload}")
            print("PASS registration")

            code, payload = client.get("/api/v1/auth/session")
            if code != 200 or payload.get("data", {}).get("user", {}).get("email") != "smoke@example.com":
                raise RuntimeError(f"Session check failed: {code} {payload}")
            print("PASS session")

            code, payload = client.request(
                "PATCH",
                "/api/v1/me",
                {"display_name": "Smoke Updated"},
                csrf=csrf,
            )
            if code != 200 or payload.get("data", {}).get("user", {}).get("display_name") != "Smoke Updated":
                raise RuntimeError(f"Profile update failed: {code} {payload}")
            print("PASS profile update")

            code, payload = client.post(
                "/api/v1/tokens",
                {"name": "Smoke automation"},
                csrf=csrf,
            )
            if code != 201 or not payload.get("data", {}).get("token"):
                raise RuntimeError(f"Token creation failed: {code} {payload}")
            raw_token = payload["data"]["token"]
            code, payload = anonymous_get(
                base_url,
                "/api/v1/auth/session",
                {"Authorization": f"Bearer {raw_token}"},
            )
            if code != 200 or payload.get("data", {}).get("auth_method") != "bearer":
                raise RuntimeError(f"Bearer token check failed: {code} {payload}")
            print("PASS API token")

            code, payload = client.get("/api/v1/instance/settings")
            if code != 200 or payload.get("data", {}).get("settings", {}).get("PASSWORD_MIN_LENGTH") != 10:
                raise RuntimeError(f"Instance settings read failed: {code} {payload}")
            code, payload = client.request(
                "PATCH",
                "/api/v1/instance/settings",
                {"INVITATION_LIFETIME_DAYS": 10},
                csrf=csrf,
            )
            if code != 200 or payload.get("data", {}).get("settings", {}).get("INVITATION_LIFETIME_DAYS") != 10:
                raise RuntimeError(f"Instance settings update failed: {code} {payload}")
            print("PASS instance settings")

            second = Client(base_url)
            code, payload = second.get("/api/v1/auth/csrf")
            second_csrf = payload.get("data", {}).get("csrf_token")
            code, payload = second.post(
                "/api/v1/auth/register",
                {
                    "email": "second@example.com",
                    "password": "a long smoke password",
                    "display_name": "Second User",
                },
                csrf=second_csrf,
            )
            if code != 201:
                raise RuntimeError(f"Second registration failed: {code} {payload}")
            code, payload = client.post(
                "/api/v1/instance/admins",
                {"email": "second@example.com"},
                csrf=csrf,
            )
            if code != 200 or not payload.get("data", {}).get("administrator", {}).get("is_admin"):
                raise RuntimeError(f"Administrator grant failed: {code} {payload}")
            code, payload = client.get("/api/v1/instance/admins")
            if code != 200 or len(payload.get("data", {}).get("administrators", [])) != 2:
                raise RuntimeError(f"Administrator list failed: {code} {payload}")
            print("PASS instance administrators")

            anonymous = Client(base_url)
            code, payload = anonymous.get("/api/v1/apps")
            if code != 401 or payload.get("error", {}).get("code") != "unauthorized":
                raise RuntimeError(f"Access control check failed: {code} {payload}")
            print("PASS access control")

            code, payload = client.post("/api/v1/auth/logout", {}, csrf=csrf)
            if code != 200:
                raise RuntimeError(f"Logout failed: {code} {payload}")
            code, payload = client.get("/api/v1/auth/session")
            if code != 401:
                raise RuntimeError(f"Session remained after logout: {code} {payload}")
            print("PASS logout")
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
