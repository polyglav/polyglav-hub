from __future__ import annotations

import re
from pathlib import Path

from flask import Flask
from flask.testing import FlaskClient
from jinja2 import Environment

TEMPLATES = Path("src/polyglav_hub/templates")


def _csrf(html: str) -> str:
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def test_templates_have_no_inline_handlers_styles_or_scripts() -> None:
    assert list(TEMPLATES.rglob("*.html"))
    for path in TEMPLATES.rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\son[a-z]+\s*=", text, re.IGNORECASE), path
        assert "style=" not in text, path
        for match in re.finditer(r"<script([^>]*)>", text, re.IGNORECASE):
            assert "src=" in match.group(1), path


def test_rendered_shell_pages_have_landmarks_labels_and_focus_support(
    app: Flask, client: FlaskClient, db
) -> None:
    assert client.get("/login").status_code == 200
    login_html = client.get("/login").get_data(as_text=True)
    assert '<main id="main-content"' in login_html
    assert 'class="skip-link" href="#main-content"' in login_html
    assert 'data-theme-toggle' not in login_html
    assert 'class="brand"' in login_html
    assert "<label for=\"email\">" in login_html
    assert "<label for=\"password\">" in login_html
    assert "aria-label" in login_html
    token = _csrf(client.get("/register").get_data(as_text=True))
    client.post(
        "/register",
        data={
            "_csrf": token,
            "display_name": "Owner",
            "email": "owner@example.com",
            "password": "a long password",
            "confirm_password": "a long password",
        },
    )
    for path in ("/home", "/apps", "/apps/catalog", "/profile", "/settings"):
        response = client.get(path)
        assert response.status_code == 200, path
        html = response.get_data(as_text=True)
        assert 'class="skip-link" href="#main-content"' in html
        assert '<main id="main-content"' in html
        assert 'aria-label=' in html
        assert '<h1' in html, path
    settings_html = client.get("/settings").get_data(as_text=True)
    assert 'aria-label="Breadcrumbs"' in settings_html
    assert 'id="confirm-dialog"' in settings_html
    assert 'aria-modal' not in settings_html  # native dialog supplies modal semantics
    js = client.get("/static/js/app.js").get_data(as_text=True)
    assert 'showModal()' in js
    assert 'dialog.close()' in js
    assert "requestSubmit()" in js
    assert 'classList.toggle("sidebar-open"' in js
    css = client.get("/static/css/base.css").get_data(as_text=True)
    assert "prefers-reduced-motion" in css
    assert ":focus-visible" in css
