from __future__ import annotations

import re

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.users import create_user


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def _register_api(client: FlaskClient, csrf: str, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a long password", "display_name": email.split("@")[0].title()},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["user"]


def _settings_form(token: str, **overrides):
    data = {
        "_csrf": token,
        "INVITATION_LIFETIME_DAYS": "7",
        "PASSWORD_MIN_LENGTH": "10",
        "SESSION_LIFETIME_DAYS": "30",
        "MAX_UPLOAD_BYTES": "16777216",
        "BASE_URL": "http://127.0.0.1:8080",
        "ALLOW_REGISTRATION": "1",
    }
    data.update(overrides)
    return data


def test_hub_settings_screen_updates_and_validation(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    anonymous = app.test_client()
    assert anonymous.get("/settings").status_code == 302
    _register_api(client, csrf, "admin@example.com")
    page = client.get("/settings")
    assert page.status_code == 200
    info_html = page.get_data(as_text=True)
    assert "Deployment configuration" in info_html
    assert "test-secret" not in info_html
    assert '<td class="muted">set</td>' in info_html
    assert "style=" not in info_html
    assert 'href="/settings?tab=system"' in info_html
    assert 'href="/settings?tab=roles"' in info_html
    assert 'href="/settings?tab=users"' in info_html
    system_page = client.get("/settings?tab=system")
    assert system_page.status_code == 200
    html = system_page.get_data(as_text=True)
    assert "Instance settings" in html
    token = _csrf(html)
    invalid = client.post(
        "/settings",
        data=_settings_form(token, PASSWORD_MIN_LENGTH="4"),
        follow_redirects=True,
    )
    assert invalid.status_code == 200
    assert "between 8 and 128" in invalid.get_data(as_text=True)
    saved = client.post(
        "/settings",
        data=_settings_form(token, PASSWORD_MIN_LENGTH="12", SESSION_LIFETIME_DAYS="20", BASE_URL="https://hub.example.com"),
        follow_redirects=True,
    )
    assert saved.status_code == 200
    assert "Settings saved." in saved.get_data(as_text=True)
    row = db.execute("SELECT value FROM instance_settings WHERE key = 'BASE_URL'").fetchone()
    assert row["value"] == '"https://hub.example.com"'
    updated_html = client.get("/settings?tab=system").get_data(as_text=True)
    assert 'value="12"' in updated_html
    assert 'value="https://hub.example.com"' in updated_html


def test_hub_settings_administrators_and_permissions(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    admin = _register_api(client, csrf, "admin@example.com")
    with transaction(db):
        other = create_user(db, "other@example.com", "Other", "a long password")
    page = client.get("/settings?tab=users")
    token = _csrf(page.get_data(as_text=True))
    granted = client.post("/settings/admins", data={"_csrf": token, "email": "other@example.com"}, follow_redirects=True)
    assert granted.status_code == 200
    assert "is now an administrator." in granted.get_data(as_text=True)
    assert db.execute("SELECT is_admin FROM users WHERE id = ?", (other["id"],)).fetchone()[0] == 1
    revoked = client.post(f"/settings/admins/{other['id']}/revoke", data={"_csrf": token}, follow_redirects=True)
    assert "is no longer an administrator." in revoked.get_data(as_text=True)
    assert db.execute("SELECT is_admin FROM users WHERE id = ?", (other["id"],)).fetchone()[0] == 0
    self_revoke = client.post(f"/settings/admins/{admin['id']}/revoke", data={"_csrf": token}, follow_redirects=True)
    assert "cannot remove your own" in self_revoke.get_data(as_text=True)
    missing = client.post("/settings/admins", data={"_csrf": token, "email": "missing@example.com"}, follow_redirects=True)
    assert "User not found." in missing.get_data(as_text=True)
    member = app.test_client()
    member_csrf = member.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    _register_api(member, member_csrf, "member@example.com")
    assert member.get("/settings").status_code == 403
    assert member.post("/settings", data=_settings_form(member_csrf)).status_code == 403
