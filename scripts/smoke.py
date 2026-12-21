from __future__ import annotations

import http.cookiejar
import json
import os
import socket
import sqlite3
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
                "kernel_version": ">=0.3.0,<0.13.0",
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
                "kernel_version": ">=0.3.0,<0.13.0",
                "entry": "entry.py:register",
                "apps": [
                    {
                        "key": "smoke-app",
                        "slug": "smoke-app",
                        "name": "Smoke App",
                        "version": "2.0.0",
                        "join_policy": "open",
                        "depends_on": {
                            "smoke-module": ">=1.0.0,<2.0.0",
                            "blocks": ">=0.1.0",
                            "pages": ">=0.1.0",
                        },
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
        if "Synced 9 package(s)" not in sync.stdout:
            raise RuntimeError("Package catalog sync did not report smoke and bundled packages")
        for bundle in ("blocks", "pages", "pages-app", "databases", "databases-app", "chat", "polyglav-app"):
            if f"  {bundle}\n" not in sync.stdout:
                raise RuntimeError(f"Bundled module package was not discovered: {bundle}")
        if "Applied package migrations:" not in sync.stdout or "smoke-module: 0001_smoke" not in sync.stdout:
            raise RuntimeError("Package sync did not report applied migrations separately")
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
            code, payload = client.request(
                "PUT",
                f"/api/v1/instance/users/{second_user_id}/roles",
                {"roles": ["member", "administrator"]},
                csrf=csrf,
            )
            if code != 200 or not payload.get("data", {}).get("user", {}).get("is_admin"):
                raise RuntimeError(f"Administrator role grant failed: {code} {payload}")
            code, payload = client.get("/api/v1/instance/users")
            if code != 200 or len(payload.get("data", {}).get("users", [])) != 2:
                raise RuntimeError(f"User list failed: {code} {payload}")
            print("PASS hub roles and users")

            code, payload = client.get("/api/v1/app-definitions")
            definitions = payload.get("data", {}).get("app_definitions", [])
            if code != 200 or sorted(item["key"] for item in definitions) != ["databases", "pages", "polyglav", "smoke-app"]:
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
            if code != 200 or "Needs attention" not in registered_home:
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
            if (
                code != 200
                or "Needs attention" not in home_html
                or "Open comments" not in home_html
            ):
                raise RuntimeError(f"Web login or Home failed: {code}")
            if not (
                home_html.index("data-theme-toggle")
                < home_html.index('action="/search"')
                < home_html.index("notification-popover")
            ):
                raise RuntimeError("Web topbar actions are out of order")
            code, apps_html = raw_request(web, "GET", "/apps")
            if code != 200 or "Smoke App" not in apps_html:
                raise RuntimeError(f"Web Apps page failed: {code}")
            code, catalog_html = raw_request(web, "GET", "/apps/catalog")
            if code != 200 or "Smoke App" not in catalog_html:
                raise RuntimeError(f"Web app catalog failed: {code}")
            code, app_html = raw_request(web, "GET", "/a/smoke-app")
            if (
                code != 200
                or "Smoke App" not in app_html
                or "app-switcher-item" not in app_html
                or "<span>Overview</span>" in app_html
            ):
                raise RuntimeError(f"Web app shell failed: {code}")
            code, locale_js = raw_request(web, "GET", "/static/js/i18n.js")
            code_json, locale_json = raw_request(web, "GET", "/locale/en.json")
            if (
                code != 200
                or "loadMessages" not in locale_js
                or code_json != 200
                or "databases.delete_record_confirm" not in locale_json
            ):
                raise RuntimeError(f"Web locale assets failed: {code} {code_json}")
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
            code, hub_settings_html = raw_request(web, "GET", "/settings?tab=system")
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
            base_app = f"/api/v1/apps/{app_id}"
            block_types = client.get(base_app + "/block-types")
            if block_types[0] != 200 or not any(
                item["key"] == "page_link" for item in block_types[1]["data"]["block_types"]
            ):
                raise RuntimeError(f"Bundled Blocks/Pages block types missing: {block_types}")
            kind = client.post(
                base_app + "/page-kinds",
                {
                    "key": "spec",
                    "name": "Spec",
                    "schema": {
                        "fields": [
                            {"key": "status", "type": "string", "required": True}
                        ]
                    },
                },
                csrf=csrf,
            )
            if kind[0] != 201:
                raise RuntimeError(f"Page kind creation failed: {kind}")
            root_page = client.post(
                base_app + "/pages",
                {"title": "Smoke page", "kind": "spec", "metadata": {"status": "draft"}},
                csrf=csrf,
            )
            if root_page[0] != 201:
                raise RuntimeError(f"Root page creation failed: {root_page}")
            root_page_id = root_page[1]["data"]["page"]["id"]
            child_page = client.post(
                base_app + "/pages",
                {"title": "Smoke child", "parent_id": root_page_id},
                csrf=csrf,
            )
            if child_page[0] != 201:
                raise RuntimeError(f"Child page creation failed: {child_page}")
            child_page_id = child_page[1]["data"]["page"]["id"]
            blocks_path = base_app + f"/blocks/pages.page/{root_page_id}"
            created_blocks = []
            for payload in (
                {"type": "heading", "text": "Smoke heading", "properties": {"level": 1}},
                {"type": "task", "text": "Smoke task", "properties": {"checked": False}},
                {"type": "image", "text": "", "properties": {"file_id": file_id}},
                {"type": "page_link", "text": "", "properties": {"page_id": child_page_id}},
            ):
                created = client.post(blocks_path, payload, csrf=csrf)
                if created[0] != 201:
                    raise RuntimeError(f"Block creation failed: {created}")
                created_blocks.append(created[1]["data"]["block"])
            reordered = client.post(
                blocks_path + "/reorder",
                {"block_ids": list(reversed([item["id"] for item in created_blocks]))},
                csrf=csrf,
            )
            if reordered[0] != 200:
                raise RuntimeError(f"Block reorder failed: {reordered}")
            task_block = next(item for item in created_blocks if item["type"] == "task")
            checked = client.request(
                "PATCH",
                base_app + f"/blocks/item/{task_block['id']}",
                {"properties": {"checked": True}},
                csrf=csrf,
            )
            if checked[0] != 200 or checked[1]["data"]["block"]["properties"]["checked"] is not True:
                raise RuntimeError(f"Task toggle failed: {checked}")
            backlinks = client.get(base_app + f"/pages/{child_page_id}/backlinks")
            if backlinks[0] != 200 or not backlinks[1]["data"]["backlinks"]:
                raise RuntimeError(f"Backlinks failed: {backlinks}")
            snapshot = client.post(
                base_app + f"/pages/{root_page_id}/snapshot",
                {"coalesce": False, "reason": "smoke"},
                csrf=csrf,
            )
            if snapshot[0] != 201:
                raise RuntimeError(f"Page snapshot failed: {snapshot}")
            snapshot_id = snapshot[1]["data"]["revision"]["id"]
            renamed = client.request(
                "PATCH",
                base_app + f"/pages/{root_page_id}",
                {"title": "Smoke page renamed"},
                csrf=csrf,
            )
            if renamed[0] != 200:
                raise RuntimeError(f"Page rename failed: {renamed}")
            restored_revision = client.post(
                base_app + f"/revisions/{snapshot_id}/restore", {}, csrf=csrf
            )
            if restored_revision[0] != 200:
                raise RuntimeError(f"Page restore failed: {restored_revision}")
            restored_page = client.get(base_app + f"/pages/{root_page_id}")
            history = client.get(base_app + f"/pages/{root_page_id}/history")
            if (
                restored_page[0] != 200
                or restored_page[1]["data"]["page"]["title"] != "Smoke page"
                or history[0] != 200
                or len(history[1]["data"]["revisions"]) < 2
            ):
                raise RuntimeError(f"Page history restore failed: {restored_page} {history}")
            current_blocks = client.get(blocks_path)
            if current_blocks[0] != 200 or not current_blocks[1]["data"]["blocks"]:
                raise RuntimeError(f"Restored page blocks missing: {current_blocks}")
            current_block_id = current_blocks[1]["data"]["blocks"][0]["id"]
            removed_page = client.request(
                "DELETE", base_app + f"/pages/{child_page_id}", csrf=csrf
            )
            if removed_page[0] != 200:
                raise RuntimeError(f"Page trash delete failed: {removed_page}")
            page_trash_id = removed_page[1]["data"]["trash_entry"]["id"]
            restored_trash = client.post(
                base_app + f"/trash/{page_trash_id}/restore", {}, csrf=csrf
            )
            if restored_trash[0] != 200:
                raise RuntimeError(f"Page trash restore failed: {restored_trash}")
            page_comment = client.post(
                base_app + "/comments",
                {
                    "target_type": "pages.page",
                    "target_id": root_page_id,
                    "anchor": {"block_id": current_block_id},
                    "body": "Page mention @second@example.com",
                },
                csrf=csrf,
            )
            if page_comment[0] != 201:
                raise RuntimeError(f"Page comment failed: {page_comment}")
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
            check_db = sqlite3.connect(database)
            try:
                for table in ("blocks", "pages", "page_kinds", "page_links"):
                    remaining = check_db.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE app_id = ?", (app_id,)
                    ).fetchone()[0]
                    if remaining:
                        raise RuntimeError(f"Uninstall left {table} rows")
            finally:
                check_db.close()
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
            imported_pages = client.get(f"/api/v1/apps/{new_app_id}/pages")
            if imported_pages[0] != 200 or len(imported_pages[1]["data"]["pages"]) != 2:
                raise RuntimeError(f"Imported pages missing: {imported_pages}")
            imported_root = next(
                item for item in imported_pages[1]["data"]["pages"]
                if item["title"] == "Smoke page"
            )
            imported_child = next(
                item for item in imported_pages[1]["data"]["pages"]
                if item["title"] == "Smoke child"
            )
            if imported_root["id"] == root_page_id or imported_child["parent_id"] != imported_root["id"]:
                raise RuntimeError(f"Imported page ids were not remapped: {imported_pages}")
            imported_blocks = client.get(
                f"/api/v1/apps/{new_app_id}/blocks/pages.page/{imported_root['id']}"
            )
            if imported_blocks[0] != 200 or len(imported_blocks[1]["data"]["blocks"]) != 4:
                raise RuntimeError(f"Imported page blocks missing: {imported_blocks}")
            imported_image = next(
                item for item in imported_blocks[1]["data"]["blocks"] if item["type"] == "image"
            )
            imported_link = next(
                item for item in imported_blocks[1]["data"]["blocks"] if item["type"] == "page_link"
            )
            if (
                imported_image["properties"]["file_id"] == file_id
                or imported_image["properties"]["file_id"] != new_file_id
                or imported_link["properties"]["page_id"] != imported_child["id"]
            ):
                raise RuntimeError(f"Imported block references were not remapped: {imported_blocks}")
            imported_backlinks = client.get(
                f"/api/v1/apps/{new_app_id}/pages/{imported_child['id']}/backlinks"
            )
            if imported_backlinks[0] != 200 or not imported_backlinks[1]["data"]["backlinks"]:
                raise RuntimeError(f"Imported backlinks missing: {imported_backlinks}")
            imported_history = client.get(
                f"/api/v1/apps/{new_app_id}/pages/{imported_root['id']}/history"
            )
            if imported_history[0] != 200 or not imported_history[1]["data"]["revisions"]:
                raise RuntimeError(f"Imported page history missing: {imported_history}")
            print("PASS files, comments, notifications, revisions, search, trash, export, uninstall, import, and pages modules")

            installed_pages = client.post(
                "/api/v1/app-definitions/pages/install", {}, csrf=csrf
            )
            if installed_pages[0] != 201 or installed_pages[1]["data"]["app"]["slug"] != "pages":
                raise RuntimeError(f"Pages app installation failed: {installed_pages}")
            pages_app_id = installed_pages[1]["data"]["app"]["id"]
            code, pages_landing = raw_request(client, "GET", "/a/pages")
            if code != 200 or "New page" not in pages_landing or "No pages yet" not in pages_landing:
                raise RuntimeError(f"Pages app landing failed: {code}")
            code, pages_removed = raw_request(client, "GET", "/a/pages/pages")
            if code != 405:
                raise RuntimeError(f"Pages duplicate index should be removed: {code}")
            code, created_page_html = raw_request(
                client,
                "POST",
                "/a/pages/pages",
                {
                    "_csrf": form_csrf(pages_landing),
                    "title": "Smoke product page",
                    "parent_id": "",
                },
            )
            if code != 200 or "Smoke product page" not in created_page_html:
                raise RuntimeError(f"Pages app page creation failed: {code}")
            code, pages_landing_populated = raw_request(client, "GET", "/a/pages")
            if (
                code != 200
                or "app-card-header" not in pages_landing_populated
                or "Smoke product page" not in pages_landing_populated
            ):
                raise RuntimeError(f"Pages app populated landing failed: {code}")
            pages_base = f"/api/v1/apps/{pages_app_id}"
            code, payload = client.get(pages_base + "/pages")
            if code != 200 or not payload.get("data", {}).get("pages"):
                raise RuntimeError(f"Pages app pages API failed: {code} {payload}")
            product_root = next(
                item for item in payload["data"]["pages"] if item["title"] == "Smoke product page"
            )
            product_child = client.post(
                pages_base + "/pages",
                {"title": "Smoke product child", "parent_id": product_root["id"]},
                csrf=csrf,
            )
            if product_child[0] != 201:
                raise RuntimeError(f"Pages app child creation failed: {product_child}")
            product_child_id = product_child[1]["data"]["page"]["id"]
            page_upload = multipart_json(
                client,
                pages_base + "/files",
                {},
                "page-image.png",
                b"page image bytes",
                csrf,
            )
            if page_upload[0] != 201:
                raise RuntimeError(f"Pages app file upload failed: {page_upload}")
            page_file_id = page_upload[1]["data"]["file"]["id"]
            product_blocks_path = pages_base + f"/blocks/pages.page/{product_root['id']}"
            product_blocks = []
            for block_payload in (
                {"type": "heading", "text": "Product heading", "properties": {"level": 2}},
                {"type": "task", "text": "Product todo", "properties": {"checked": False}},
                {"type": "image", "text": "", "properties": {"file_id": page_file_id}},
                {"type": "page_link", "text": "", "properties": {"page_id": product_child_id}},
            ):
                created = client.post(product_blocks_path, block_payload, csrf=csrf)
                if created[0] != 201:
                    raise RuntimeError(f"Pages app block creation failed: {created}")
                product_blocks.append(created[1]["data"]["block"])
            reordered = client.post(
                product_blocks_path + "/reorder",
                {"block_ids": list(reversed([item["id"] for item in product_blocks]))},
                csrf=csrf,
            )
            if reordered[0] != 200:
                raise RuntimeError(f"Pages app block reorder failed: {reordered}")
            page_comment = client.post(
                pages_base + "/comments",
                {
                    "target_type": "pages.page",
                    "target_id": product_root["id"],
                    "anchor": {"block_id": product_blocks[0]["id"]},
                    "body": "Smoke page comment",
                },
                csrf=csrf,
            )
            if page_comment[0] != 201:
                raise RuntimeError(f"Pages app page comment failed: {page_comment}")
            product_snapshot = client.post(
                pages_base + f"/pages/{product_root['id']}/snapshot",
                {"coalesce": False, "reason": "smoke"},
                csrf=csrf,
            )
            if product_snapshot[0] != 201:
                raise RuntimeError(f"Pages app snapshot failed: {product_snapshot}")
            code, product_editor = raw_request(
                client, "GET", f"/a/pages/pages/{product_root['id']}"
            )
            if (
                code != 200
                or "data-page-editor" not in product_editor
                or "data-slash-menu" not in product_editor
                or "data-comments-panel" not in product_editor
                or "Product heading" not in product_editor
                or "page-image.png" not in product_editor
            ):
                raise RuntimeError(f"Pages app editor screen failed: {code}")
            for suffix, marker in (
                ("backlinks", "Backlinks"),
                ("history", "History"),
                ("settings", "Metadata"),
            ):
                code, page_screen = raw_request(
                    client, "GET", f"/a/pages/pages/{product_root['id']}/{suffix}"
                )
                if code != 200 or marker not in page_screen:
                    raise RuntimeError(f"Pages app {suffix} screen failed: {code}")
            code, kinds_screen = raw_request(client, "GET", "/a/pages/page-kinds")
            if code != 200 or "Page kinds" not in kinds_screen:
                raise RuntimeError(f"Pages app kinds screen failed: {code}")
            product_search = client.get("/api/v1/search?q=Product&scope=global")
            if product_search[0] != 200 or not product_search[1].get("data", {}).get("results"):
                raise RuntimeError(f"Pages app search failed: {product_search}")
            code, product_archive, _headers = request_bytes(
                client, "GET", pages_base + "/export"
            )
            if code != 200 or not product_archive.startswith(b"PK"):
                raise RuntimeError(f"Pages app archive export failed: {code}")
            removed_pages = client.post(
                pages_base + "/uninstall",
                {"confirm_slug": "pages", "archive_confirmed": True},
                csrf=csrf,
            )
            if removed_pages[0] != 200:
                raise RuntimeError(f"Pages app uninstall failed: {removed_pages}")
            check_db = sqlite3.connect(database)
            try:
                for table in ("blocks", "pages", "page_links", "page_kinds"):
                    remaining = check_db.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE app_id = ?", (pages_app_id,)
                    ).fetchone()[0]
                    if remaining:
                        raise RuntimeError(f"Pages app uninstall left {table} rows")
            finally:
                check_db.close()
            imported_pages_app = multipart_json(
                client,
                "/api/v1/apps/import",
                {},
                "pages-app-export.zip",
                product_archive,
                csrf,
            )
            if imported_pages_app[0] != 201:
                raise RuntimeError(f"Pages app archive import failed: {imported_pages_app}")
            imported_pages_id = imported_pages_app[1]["data"]["app"]["id"]
            if imported_pages_id == pages_app_id:
                raise RuntimeError("Pages app import reused the old app identifier")
            imported_product_pages = client.get(
                f"/api/v1/apps/{imported_pages_id}/pages"
            )
            if imported_product_pages[0] != 200 or len(imported_product_pages[1]["data"]["pages"]) != 2:
                raise RuntimeError(f"Imported Pages app data missing: {imported_product_pages}")
            code, imported_landing = raw_request(client, "GET", "/a/pages")
            if code != 200 or "Smoke product page" not in imported_landing:
                raise RuntimeError(f"Imported Pages app landing failed: {code}")
            print("PASS Pages app screens, comments, history, archive, and uninstall")

            installed_databases = client.post(
                "/api/v1/app-definitions/databases/install", {}, csrf=csrf
            )
            if installed_databases[0] != 201 or installed_databases[1]["data"]["app"]["slug"] != "databases":
                raise RuntimeError(f"Databases app installation failed: {installed_databases}")
            databases_app_id = installed_databases[1]["data"]["app"]["id"]
            code, db_landing = raw_request(client, "GET", "/a/databases")
            if code != 200 or "New database" not in db_landing:
                raise RuntimeError(f"Databases app landing failed: {code}")
            code, db_index = raw_request(client, "GET", "/a/databases/databases")
            if code != 405:
                raise RuntimeError(f"Databases duplicate index should be removed: {code}")
            code, db_created_page = raw_request(
                client,
                "POST",
                "/a/databases/databases",
                {
                    "_csrf": form_csrf(db_landing),
                    "title": "Smoke recipes",
                    "description": "Smoke database",
                },
            )
            if (
                code != 200
                or "Smoke recipes" not in db_created_page
                or 'data-database-field="title"' not in db_created_page
            ):
                raise RuntimeError(f"Databases app database creation failed: {code}")
            code, db_landing_populated = raw_request(client, "GET", "/a/databases")
            if (
                code != 200
                or "app-card-header" not in db_landing_populated
                or "Smoke recipes" not in db_landing_populated
            ):
                raise RuntimeError(f"Databases app populated landing failed: {code}")
            db_api = f"/api/v1/apps/{databases_app_id}/databases"
            code, payload = client.get(db_api)
            if code != 200 or not payload.get("data", {}).get("databases"):
                raise RuntimeError(f"Databases app database API failed: {code} {payload}")
            recipes_db = payload["data"]["databases"][0]["id"]
            ingredients_db = client.post(
                db_api, {"title": "Smoke ingredients"}, csrf=csrf
            )
            if ingredients_db[0] != 201:
                raise RuntimeError(f"Ingredient database creation failed: {ingredients_db}")
            ingredients_db = ingredients_db[1]["data"]["database"]["id"]
            ingredients_base = f"{db_api}/{ingredients_db}"
            flour = client.post(
                ingredients_base + "/records",
                {"title": "Flour", "values": {}},
                csrf=csrf,
            )
            if flour[0] != 201:
                raise RuntimeError(f"Ingredient record creation failed: {flour}")
            flour_id = flour[1]["data"]["record"]["id"]
            recipes_base = f"{db_api}/{recipes_db}"
            created_fields = {}
            for payload in (
                {"name": "Status", "type": "select", "key": "status", "config": {"options": ["Draft", "Published"]}},
                {"name": "Score", "type": "number", "key": "score"},
                {"name": "Updated", "type": "date", "key": "updated"},
                {"name": "Ingredients", "type": "relation", "key": "ingredients", "config": {"database_id": ingredients_db, "multiple": True}},
                {"name": "Page", "type": "page_reference", "key": "page"},
            ):
                created = client.post(
                    recipes_base + "/attributes", payload, csrf=csrf
                )
                if created[0] != 201:
                    raise RuntimeError(f"Database field creation failed: {created}")
                created_fields[payload["key"]] = created[1]["data"]["attribute"]["id"]
            imported_page = next(
                item for item in imported_product_pages[1]["data"]["pages"]
                if not item.get("parent_id")
            )
            imported_page_id = imported_page["id"]
            imported_page_title = imported_page["title"]
            bread = client.post(
                recipes_base + "/records",
                {
                    "title": "Bread",
                    "values": {
                        "status": "Published",
                        "score": 5,
                        "updated": "2026-12-18",
                        "ingredients": [flour_id],
                        "page": [
                            {"app_id": imported_pages_id, "page_id": imported_page_id}
                        ],
                    },
                },
                csrf=csrf,
            )
            if bread[0] != 201:
                raise RuntimeError(f"Database record creation failed: {bread}")
            bread_record = bread[1]["data"]["record"]
            bread_id = bread_record["id"]
            if (
                bread_record["values"]["ingredients"][0]["title"] != "Flour"
                or bread_record["values"]["page"][0]["title"] != imported_page_title
            ):
                raise RuntimeError(f"Database relation/page resolution failed: {bread_record}")
            soup = client.post(
                recipes_base + "/records",
                {
                    "title": "Soup",
                    "values": {"status": "Draft", "score": 3, "updated": "2026-12-19"},
                },
                csrf=csrf,
            )
            if soup[0] != 201:
                raise RuntimeError(f"Second database record creation failed: {soup}")
            soup_id = soup[1]["data"]["record"]["id"]
            view_ids = {}
            for view_payload in (
                {"name": "By status", "type": "board", "config": {"group_by": "status"}},
                {"name": "Calendar", "type": "calendar", "config": {"date_field": "updated"}},
                {"name": "Gallery", "type": "gallery", "config": {"fields": ["status"]}},
                {"name": "Compact", "type": "list"},
                {"name": "Published", "type": "table", "config": {"fields": ["status", "score"], "filters": [{"field": "status", "operator": "is", "value": "Published"}], "sorts": [{"field": "score", "direction": "desc"}]}},
            ):
                created = client.post(recipes_base + "/views", view_payload, csrf=csrf)
                if created[0] != 201:
                    raise RuntimeError(f"Database view creation failed: {created}")
                view_ids[view_payload["name"]] = created[1]["data"]["view"]["id"]
            query = client.get(
                recipes_base + f"/records?view_id={view_ids['Published']}"
            )
            if query[0] != 200 or [item["title"] for item in query[1]["data"]["records"]] != ["Bread"]:
                raise RuntimeError(f"Database filtered query failed: {query}")
            csv_response = request_bytes(
                client, "GET", recipes_base + f"/export.csv?view_id={view_ids['Published']}"
            )
            if (
                csv_response[0] != 200
                or not csv_response[1].startswith(b"Title,Status,Score,")
                or b"Bread,Published,5" not in csv_response[1]
            ):
                raise RuntimeError(f"Database CSV export failed: {csv_response[0]}")
            code, db_page_html = raw_request(
                client, "GET", f"/a/databases/databases/{recipes_db}?view={view_ids['Published']}"
            )
            if (
                code != 200
                or "Bread" not in db_page_html
                or "Soup" in db_page_html
                or "Archive database" not in db_page_html
                or f"/a/databases/databases/{recipes_db}/delete" not in db_page_html
            ):
                raise RuntimeError(f"Databases app table view failed: {code}")
            for name, path, marker in (
                ("By status", f"/a/databases/databases/{recipes_db}?view={view_ids['By status']}", "db-board"),
                ("Calendar", f"/a/databases/databases/{recipes_db}?view={view_ids['Calendar']}&month=2026-12", "Bread"),
                ("Gallery", f"/a/databases/databases/{recipes_db}?view={view_ids['Gallery']}", "db-gallery"),
                ("Compact", f"/a/databases/databases/{recipes_db}?view={view_ids['Compact']}", "db-record-list"),
            ):
                code, view_html = raw_request(client, "GET", path)
                if code != 200 or marker not in view_html:
                    raise RuntimeError(f"Databases app {name} view failed: {code}")
            comment = client.post(
                f"/api/v1/apps/{databases_app_id}/comments",
                {
                    "target_type": "databases.record",
                    "target_id": bread_id,
                    "anchor": {"field": "status"},
                    "body": "Smoke database comment",
                },
                csrf=csrf,
            )
            if comment[0] != 201:
                raise RuntimeError(f"Database record comment failed: {comment}")
            record_full_path = f"/a/databases/databases/{recipes_db}/records/{bread_id}"
            code, record_html = raw_request(client, "GET", record_full_path)
            if (
                code != 200
                or "data-record-editor" not in record_html
                or "Smoke database comment" not in record_html
                or "Flour" not in record_html
                or imported_page_title not in record_html
            ):
                raise RuntimeError(f"Database record full page failed: {code}")
            renamed = client.request(
                "PATCH",
                f"/api/v1/apps/{databases_app_id}/records/{bread_id}",
                {"title": "Bread updated"},
                csrf=csrf,
            )
            if renamed[0] != 200:
                raise RuntimeError(f"Database record update failed: {renamed}")
            code, history_html = raw_request(client, "GET", record_full_path + "/history")
            if code != 200 or "1.2" not in history_html:
                raise RuntimeError(f"Database record history failed: {code}")
            history_data = client.get(
                f"/api/v1/apps/{databases_app_id}/records/{bread_id}/history"
            )
            if history_data[0] != 200 or not history_data[1]["data"]["revisions"]:
                raise RuntimeError(f"Database history API failed: {history_data}")
            first_revision = history_data[1]["data"]["revisions"][-1]["id"]
            code, restored_history = raw_request(
                client,
                "POST",
                f"/a/databases/databases/{recipes_db}/records/{bread_id}/history/{first_revision}/restore",
                {"_csrf": form_csrf(history_html)},
            )
            if code != 200:
                raise RuntimeError(f"Database record history restore failed: {code}")
            restored_record = client.get(
                f"/api/v1/apps/{databases_app_id}/records/{bread_id}"
            )
            if restored_record[0] != 200 or restored_record[1]["data"]["record"]["title"] != "Bread":
                raise RuntimeError(f"Database record restore verification failed: {restored_record}")
            recorded_soup = client.request(
                "DELETE", f"/api/v1/apps/{databases_app_id}/records/{soup_id}", csrf=csrf
            )
            if recorded_soup[0] != 200:
                raise RuntimeError(f"Database record trash failed: {recorded_soup}")
            soup_trash = recorded_soup[1]["data"]["trash_entry"]["id"]
            restored_soup = client.post(
                f"/api/v1/apps/{databases_app_id}/trash/{soup_trash}/restore", {}, csrf=csrf
            )
            if restored_soup[0] != 200:
                raise RuntimeError(f"Database record trash restore failed: {restored_soup}")
            code, designer_html = raw_request(
                client, "GET", f"/a/databases/databases/{recipes_db}/design"
            )
            if code != 200 or "data-designer" not in designer_html:
                raise RuntimeError(f"Databases designer failed: {code}")
            code, db_search = client.get("/api/v1/search?q=Bread&scope=global")
            if code != 200 or not db_search["data"]["results"]:
                raise RuntimeError(f"Database search failed: {db_search}")
            code, db_archive_bytes, _headers = request_bytes(
                client, "GET", f"/api/v1/apps/{databases_app_id}/export"
            )
            if code != 200 or not db_archive_bytes.startswith(b"PK"):
                raise RuntimeError("Database archive export failed")
            removed_databases = client.post(
                f"/api/v1/apps/{databases_app_id}/uninstall",
                {"confirm_slug": "databases", "archive_confirmed": True},
                csrf=csrf,
            )
            if removed_databases[0] != 200:
                raise RuntimeError(f"Databases app uninstall failed: {removed_databases}")
            check_db = sqlite3.connect(database)
            try:
                for table in (
                    "database_page_references", "database_relations", "database_records",
                    "database_views", "database_attributes", "databases",
                ):
                    if check_db.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE app_id = ?", (databases_app_id,)
                    ).fetchone()[0]:
                        raise RuntimeError(f"Databases app uninstall left {table} rows")
            finally:
                check_db.close()
            imported_databases = multipart_json(
                client,
                "/api/v1/apps/import",
                {},
                "databases-app-export.zip",
                db_archive_bytes,
                csrf,
            )
            if imported_databases[0] != 201:
                raise RuntimeError(f"Databases app archive import failed: {imported_databases}")
            imported_databases_id = imported_databases[1]["data"]["app"]["id"]
            if imported_databases_id == databases_app_id:
                raise RuntimeError("Databases app import reused the old app identifier")
            imported_db_list = client.get(
                f"/api/v1/apps/{imported_databases_id}/databases"
            )
            if (
                imported_db_list[0] != 200
                or len(imported_db_list[1]["data"]["databases"]) != 2
            ):
                raise RuntimeError(f"Imported databases missing: {imported_db_list}")
            imported_recipes = next(
                item for item in imported_db_list[1]["data"]["databases"]
                if item["title"] == "Smoke recipes"
            )
            imported_records = client.get(
                f"/api/v1/apps/{imported_databases_id}/databases/{imported_recipes['id']}/records"
            )
            imported_titles = {
                item["title"] for item in imported_records[1]["data"]["records"]
            }
            if imported_records[0] != 200 or imported_titles != {"Bread", "Soup"}:
                raise RuntimeError(f"Imported database records were not restored: {imported_records}")
            code, imported_db_page = raw_request(
                client, "GET", f"/a/databases/databases/{imported_recipes['id']}"
            )
            if code != 200 or "Bread" not in imported_db_page:
                raise RuntimeError(f"Imported Databases web page failed: {code}")
            print("PASS Databases app screens, views, queries, CSV, comments, history, trash, archive, and uninstall")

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
