from __future__ import annotations

import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import tempfile
import re
import time
import urllib.error
import urllib.parse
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


def raw_request(
    client: Client,
    method: str,
    path: str,
    fields: dict[str, str] | None = None,
) -> tuple[int, str]:
    data = urllib.parse.urlencode(fields).encode("utf-8") if fields is not None else None
    headers = {}
    if fields is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = urllib.request.Request(
        f"{client.base_url}{path}", data=data, headers=headers, method=method
    )
    try:
        with client.opener.open(request, timeout=10.0) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", errors="replace")


def form_csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    if not match:
        raise RuntimeError("CSRF field missing from HTML form")
    return match.group(1)


def multipart_json(
    client: Client,
    path: str,
    fields: dict[str, str],
    filename: str,
    content: bytes,
    csrf: str,
) -> tuple[int, dict[str, Any]]:
    boundary = "----polyglav-smoke-boundary"
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        )
    chunks.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
            f'filename="{filename}"\r\nContent-Type: application/zip\r\n\r\n'
        ).encode()
    )
    chunks.append(content)
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    request = urllib.request.Request(
        f"{client.base_url}{path}",
        data=b"".join(chunks),
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "X-CSRF-Token": csrf,
        },
        method="POST",
    )
    try:
        with client.opener.open(request, timeout=10.0) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8", errors="replace"))


def request_bytes(client: Client, method: str, path: str, csrf: str | None = None) -> tuple[int, bytes, dict[str, str]]:
    headers = {"X-CSRF-Token": csrf} if csrf else {}
    request = urllib.request.Request(f"{client.base_url}{path}", headers=headers, method=method)
    try:
        with client.opener.open(request, timeout=10.0) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def write_smoke_packages(root: Path) -> Path:
    packages = root / "packages"
    module = packages / "smoke-module"
    (module / "migrations").mkdir(parents=True)
    (module / "manifest.json").write_text(
        json.dumps(
            {
                "key": "smoke-module",
                "name": "Smoke Module",
                "version": "1.0.0",
                "api_version": 1,
                "kernel_version": ">=0.3.0,<0.7.0",
                "entry": "entry.py:register",
                "migrations": "migrations",
                "modules": [
                    {
                        "key": "smoke-module",
                        "name": "Smoke Module",
                        "version": "1.0.0",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (module / "entry.py").write_text(
        "def register(context):\n    context.add_tool({'key': 'smoke.module_tool'})\n",
        encoding="utf-8",
    )
    (module / "migrations" / "0001_smoke.sql").write_text(
        "CREATE TABLE smoke_module_rows (id TEXT PRIMARY KEY, app_id TEXT NOT NULL);\n",
        encoding="utf-8",
    )
    app = packages / "smoke-app-pkg"
    app.mkdir(parents=True)
    (app / "manifest.json").write_text(
        json.dumps(
            {
                "key": "smoke-app-pkg",
                "name": "Smoke App Package",
                "version": "2.0.0",
                "api_version": 1,
                "kernel_version": ">=0.3.0,<0.7.0",
                "entry": "entry.py:register",
                "apps": [
                    {
                        "key": "smoke-app",
                        "slug": "smoke-app",
                        "name": "Smoke App",
                        "version": "2.0.0",
                        "join_policy": "open",
                        "depends_on": {"smoke-module": ">=1.0.0,<2.0.0"},
                        "settings": {
                            "show_header": {"type": "boolean", "default": True}
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (app / "entry.py").write_text(
        "def register(context):\n"
        "    context.add_tool({'key': 'smoke.app_tool'})\n"
        "    context.add_comment_target({\n"
        "        'key': 'smoke.comment',\n"
        "        'exists': lambda connection, app_id, target_id: target_id == 'doc-1',\n"
        "        'can_access': lambda connection, app_id, target_id, user_id: True,\n"
        "        'validate_anchor': lambda connection, app_id, target_id, anchor: anchor,\n"
        "        'title': lambda connection, app_id, target_id: 'Smoke target',\n"
        "        'url': lambda connection, app_id, target_id: '/a/smoke-app',\n"
        "    })\n"
        "    context.add_revision_handler({\n"
        "        'key': 'smoke.doc',\n"
        "        'exists': lambda connection, app_id, target_id: target_id == 'doc-1',\n"
        "        'restore': lambda connection, revision: {'restored': True},\n"
        "    })\n"
        "    context.add_trash_handler({\n"
        "        'key': 'smoke.doc',\n"
        "        'restore': lambda connection, entry: None,\n"
        "        'purge': lambda connection, entry: None,\n"
        "    })\n"
        "    context.add_export_handler({\n"
        "        'key': 'smoke.data',\n"
        "        'export': lambda connection, app_id: {'items': [1]},\n"
        "        'import_': lambda connection, app_id, payload, file_ids: {},\n"
        "    })\n"
        "    context.add_uninstall_handler({'key': 'smoke.cleanup', 'cleanup': lambda connection, app_id: None})\n",
        encoding="utf-8",
    )
    return packages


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
        packages_dir = write_smoke_packages(root)
        env["POLYGLAV_HUB_PACKAGES_DIRS"] = str(packages_dir)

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

        sync = run_checked(
            [sys.executable, "-m", "polyglav_hub", "packages", "sync"],
            env,
        )
        if "Synced 2 package(s)" not in sync.stdout:
            raise RuntimeError("Package catalog sync did not report both packages")
        print("PASS package catalog sync")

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
            second_user_id = payload["data"]["user"]["id"]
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

            code, payload = client.get("/api/v1/app-definitions")
            definitions = payload.get("data", {}).get("app_definitions", [])
            if code != 200 or [item["key"] for item in definitions] != ["smoke-app"]:
                raise RuntimeError(f"App catalog check failed: {code} {payload}")
            code, payload = client.post(
                "/api/v1/app-definitions/smoke-app/install",
                {},
                csrf=csrf,
            )
            if code != 201 or payload.get("data", {}).get("app", {}).get("definition_version") != "2.0.0":
                raise RuntimeError(f"App installation failed: {code} {payload}")
            app_id = payload["data"]["app"]["id"]
            duplicate = client.post(
                "/api/v1/app-definitions/smoke-app/install",
                {},
                csrf=csrf,
            )
            if duplicate[0] != 409:
                raise RuntimeError(f"Duplicate app installation was not blocked: {duplicate}")
            code, payload = client.get(f"/api/v1/apps/{app_id}/settings")
            if code != 200 or payload.get("data", {}).get("settings") != {"show_header": True}:
                raise RuntimeError(f"Declared app settings failed: {code} {payload}")
            code, payload = client.request(
                "PATCH",
                f"/api/v1/apps/{app_id}/settings",
                {"settings": {"show_header": False}},
                csrf=csrf,
            )
            if code != 200 or payload.get("data", {}).get("settings", {}).get("show_header") is not False:
                raise RuntimeError(f"App settings update failed: {code} {payload}")
            code, payload = client.get(f"/api/v1/apps/{app_id}/packages")
            if code != 200 or payload.get("data", {}).get("healthy") is not True:
                raise RuntimeError(f"App package diagnostics failed: {code} {payload}")
            if code == 200 and "manifest_path" in str(payload):
                raise RuntimeError("App package diagnostics leaked a filesystem path")
            code, payload = client.post(f"/api/v1/apps/{app_id}/disable", {}, csrf=csrf)
            if code != 200:
                raise RuntimeError(f"App disable failed: {code} {payload}")
            if client.get(f"/api/v1/apps/{app_id}")[0] != 404:
                raise RuntimeError("Disabled app remained accessible")
            code, payload = client.post(f"/api/v1/apps/{app_id}/enable", {}, csrf=csrf)
            if code != 200 or client.get(f"/api/v1/apps/{app_id}")[0] != 200:
                raise RuntimeError(f"App enable failed: {code} {payload}")
            code, payload = client.request(
                "PUT",
                f"/api/v1/apps/{app_id}/visibility/{second_user_id}",
                {"visible": False},
                csrf=csrf,
            )
            if code != 200 or payload.get("data", {}).get("visible") is not False:
                raise RuntimeError(f"App visibility update failed: {code} {payload}")
            hidden_list = second.get("/api/v1/apps")
            if hidden_list[0] != 200 or hidden_list[1].get("data", {}).get("unavailable_apps") != []:
                raise RuntimeError(f"Hidden app was listed: {hidden_list}")
            print("PASS app catalog, settings, packages, and lifecycle")

            anonymous = Client(base_url)
            code, payload = anonymous.get("/api/v1/apps")
            if code != 401 or payload.get("error", {}).get("code") != "unauthorized":
                raise RuntimeError(f"Access control check failed: {code} {payload}")
            print("PASS access control")

            web_signup = Client(base_url)
            code, register_html = raw_request(web_signup, "GET", "/register")
            register_csrf = form_csrf(register_html)
            code, registered_home = raw_request(
                web_signup,
                "POST",
                "/register",
                {
                    "_csrf": register_csrf,
                    "display_name": "Web Smoke",
                    "email": "web-smoke@example.com",
                    "password": "a long smoke password",
                    "confirm_password": "a long smoke password",
                },
            )
            if code != 200 or "Continue" not in registered_home:
                raise RuntimeError(f"Web registration failed: {code}")
            web = Client(base_url)
            code, login_html = raw_request(web, "GET", "/login")
            if code != 200 or "Sign in" not in login_html:
                raise RuntimeError(f"Web login page failed: {code}")
            login_csrf = form_csrf(login_html)
            code, home_html = raw_request(
                web,
                "POST",
                "/login",
                {
                    "_csrf": login_csrf,
                    "email": "smoke@example.com",
                    "password": "a long smoke password",
                },
            )
            if code != 200 or "Continue" not in home_html or "Smoke App" not in home_html:
                raise RuntimeError(f"Web login or Home failed: {code}")
            code, apps_html = raw_request(web, "GET", "/apps")
            if code != 200 or "Smoke App" not in apps_html:
                raise RuntimeError(f"Web Apps page failed: {code}")
            code, catalog_html = raw_request(web, "GET", "/apps/catalog")
            if code != 200 or "Smoke App" not in catalog_html:
                raise RuntimeError(f"Web app catalog failed: {code}")
            code, app_html = raw_request(web, "GET", "/a/smoke-app")
            if code != 200 or "Smoke App" not in app_html:
                raise RuntimeError(f"Web app shell failed: {code}")
            code, settings_html = raw_request(web, "GET", "/a/smoke-app/settings")
            if code != 200 or "setting-show_header" not in settings_html:
                raise RuntimeError(f"Web app settings page failed: {code}")
            settings_csrf = form_csrf(settings_html)
            code, saved_html = raw_request(
                web,
                "POST",
                "/a/smoke-app/settings",
                {
                    "_csrf": settings_csrf,
                    "description": "Smoke web description",
                    "join_policy": "invite_only",
                    "setting-show_header": "1",
                },
            )
            if code != 200 or "Smoke web description" not in saved_html:
                raise RuntimeError(f"Web app settings update failed: {code}")
            code, access_html = raw_request(web, "GET", "/a/smoke-app/access")
            if code != 200 or "People" not in access_html:
                raise RuntimeError(f"Web app access page failed: {code}")
            code, packages_html = raw_request(web, "GET", "/a/smoke-app/packages")
            if code != 200 or "Read-only dependency" not in packages_html:
                raise RuntimeError(f"Web app packages page failed: {code}")
            code, profile_html = raw_request(web, "GET", "/profile")
            if code != 200 or "Account details" not in profile_html:
                raise RuntimeError(f"Web profile page failed: {code}")
            code, hub_settings_html = raw_request(web, "GET", "/settings")
            if code != 200 or "Instance settings" not in hub_settings_html:
                raise RuntimeError(f"Web hub settings page failed: {code}")
            logout_csrf = form_csrf(profile_html)
            code, logout_html = raw_request(
                web, "POST", "/logout", {"_csrf": logout_csrf}
            )
            if code != 200 or "Sign in" not in logout_html:
                raise RuntimeError(f"Web logout failed: {code}")
            code, denied_html = raw_request(web, "GET", "/home")
            if code != 200 or "Sign in" not in denied_html:
                raise RuntimeError("Web logout did not end the browser session")
            print("PASS web shell, apps, settings, access, packages, profile, and logout")

            requested = second.post(
                f"/api/v1/apps/{app_id}/access-requests",
                {"message": "Smoke access"},
                csrf=second_csrf,
            )
            if requested[0] != 201:
                raise RuntimeError(f"Access request failed: {requested}")
            request_id = requested[1]["data"]["access_request"]["id"]
            approved = client.post(
                f"/api/v1/apps/{app_id}/access-requests/{request_id}/approve",
                {},
                csrf=csrf,
            )
            if approved[0] != 200:
                raise RuntimeError(f"Access approval failed: {approved}")
            uploaded = multipart_json(
                client,
                f"/api/v1/apps/{app_id}/files",
                {},
                "smoke.txt",
                b"smoke attachment",
                csrf,
            )
            if uploaded[0] != 201 or not uploaded[1].get("data", {}).get("file", {}).get("id"):
                raise RuntimeError(f"File upload failed: {uploaded}")
            file_id = uploaded[1]["data"]["file"]["id"]
            comment = client.post(
                f"/api/v1/apps/{app_id}/comments",
                {
                    "target_type": "smoke.comment",
                    "target_id": "doc-1",
                    "body": "Mention @second@example.com",
                    "attachment_ids": [file_id],
                },
                csrf=csrf,
            )
            if comment[0] != 201:
                raise RuntimeError(f"Comment creation failed: {comment}")
            inbox = second.get("/api/v1/notifications")
            if inbox[0] != 200 or inbox[1].get("data", {}).get("unread_count", 0) < 1:
                raise RuntimeError(f"Notification delivery failed: {inbox}")
            notice_id = inbox[1]["data"]["notifications"][0]["id"]
            marked = second.post(f"/api/v1/notifications/{notice_id}/read", {}, csrf=second_csrf)
            if marked[0] != 200:
                raise RuntimeError(f"Notification read failed: {marked}")
            revision = client.post(
                f"/api/v1/apps/{app_id}/revisions",
                {
                    "target_type": "smoke.doc",
                    "target_id": "doc-1",
                    "data": {"title": "Smoke"},
                    "reason": "smoke",
                },
                csrf=csrf,
            )
            if revision[0] != 201:
                raise RuntimeError(f"Revision creation failed: {revision}")
            search = client.get("/api/v1/search?q=Smoke&scope=global")
            if search[0] != 200 or not search[1].get("data", {}).get("results"):
                raise RuntimeError(f"Search failed: {search}")
            trash = client.get(f"/api/v1/apps/{app_id}/trash")
            if trash[0] != 200:
                raise RuntimeError(f"Trash listing failed: {trash}")
            code, archive_bytes, archive_headers = request_bytes(
                client, "GET", f"/api/v1/apps/{app_id}/export"
            )
            if code != 200 or not archive_bytes.startswith(b"PK"):
                raise RuntimeError(f"Archive export failed: {code} {archive_headers}")
            uninstalled = client.post(
                f"/api/v1/apps/{app_id}/uninstall",
                {"confirm_slug": "smoke-app", "archive_confirmed": True},
                csrf=csrf,
            )
            if uninstalled[0] != 200:
                raise RuntimeError(f"Uninstall failed: {uninstalled}")
            if client.get(f"/api/v1/apps/{app_id}")[0] != 404:
                raise RuntimeError("Uninstalled app remained accessible")
            imported = multipart_json(
                client,
                "/api/v1/apps/import",
                {},
                "smoke-export.zip",
                archive_bytes,
                csrf,
            )
            if imported[0] != 201 or imported[1].get("data", {}).get("app", {}).get("slug") != "smoke-app":
                raise RuntimeError(f"Archive import failed: {imported}")
            new_app_id = imported[1]["data"]["app"]["id"]
            if new_app_id == app_id:
                raise RuntimeError("Archive import reused the old app identifier")
            imported_files = client.get(f"/api/v1/apps/{new_app_id}/files")
            if imported_files[0] != 200 or len(imported_files[1].get("data", {}).get("files", [])) != 1:
                raise RuntimeError(f"Imported files missing: {imported_files}")
            new_file_id = imported_files[1]["data"]["files"][0]["id"]
            code, file_bytes, _headers = request_bytes(
                client, "GET", f"/api/v1/apps/{new_app_id}/files/{new_file_id}"
            )
            if code != 200 or file_bytes != b"smoke attachment":
                raise RuntimeError(f"Imported file download failed: {code}")
            post_search = client.get("/api/v1/search?q=Smoke&scope=global")
            if post_search[0] != 200 or not post_search[1].get("data", {}).get("results"):
                raise RuntimeError(f"Search after import failed: {post_search}")
            print("PASS files, comments, notifications, revisions, search, trash, export, uninstall, and import")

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
