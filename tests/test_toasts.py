from __future__ import annotations

import re
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient


def test_flash_messages_render_as_top_right_toasts(app: Flask, client: FlaskClient, db) -> None:
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    )
    response = client.post(
        "/profile",
        data={"_csrf": csrf, "display_name": "Changed", "email": "owner@example.com"},
        follow_redirects=True,
    )
    html = response.get_data(as_text=True)
    assert "Profile saved." in html
    assert 'class="toast toast-success"' in html
    assert 'data-toast-category="success"' in html
    main = html.split('<main id="main-content"', 1)[1].split("</main>", 1)[0]
    assert "Profile saved." not in main
    assert "/static/js/toast.js" in html or "/static/js/app.js" in html
    assert re.search(r"\.toast-stack\s*\{[^}]*top:", Path("src/polyglav_hub/static/css/components.css").read_text())
