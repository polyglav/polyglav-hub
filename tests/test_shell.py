from __future__ import annotations

from flask import Flask, g, render_template_string
from flask.testing import FlaskClient

from polyglav_hub.auth import create_session, current_user
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import get_app_by_slug, install_app
from polyglav_hub.domain.permissions import app_access
from polyglav_hub.domain.users import create_user


def test_web_error_page_uses_base_shell_and_csrf_cookie(client: FlaskClient) -> None:
    response = client.get("/missing-page")
    assert response.status_code == 404
    html = response.get_data(as_text=True)
    assert '<a class="skip-link" href="#main-content">' in html
    assert 'class="sidebar"' in html
    assert 'class="topbar"' in html
    assert 'data-theme-toggle' in html
    assert "http://127.0.0.1" not in html
    assert "onclick=" not in html.lower()
    assert "polyglav_hub_csrf" in response.headers.get("Set-Cookie", "")
    assert "Not found" in html


def test_app_shell_navigation_uses_installed_app_context(app: Flask, client: FlaskClient, db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        installed = install_app(
            db,
            owner["id"],
            {"key": "pages", "name": "Pages", "slug": "pages", "join_policy": "open"},
        )
        _session, token = create_session(db, owner["id"])

    @app.get("/shell-app/<slug>")
    def page_route(slug: str):
        user = current_user()
        row = get_app_by_slug(db, slug)
        data, membership = app_access(db, row["id"], user["id"], "app.read")
        g.app = data
        g.membership = membership
        return render_template_string(
            '{% extends "base.html" %}{% block content %}<h1>Landing {{ app_name }}</h1>{% endblock %}',
            app_name=g.app["name"],
        )

    @app.get("/home")
    def home_route():
        return "Home"

    client.set_cookie(app.config["AUTH_COOKIE_NAME"], token)
    response = client.get("/shell-app/pages")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Landing Pages" in html
    assert f'href="/a/{installed["slug"]}"' in html
    assert 'href="/a/pages/settings"' in html
    assert 'href="/a/pages/access"' in html
    assert 'href="/a/pages/packages"' in html
    assert 'href="/profile"' in html
    assert "Overview" not in html
    assert "app-switcher-item" in html
    assert 'class="switcher-sub"' in html
    assert html.index("data-theme-toggle") < html.index("/a/pages/search") < html.index("notification-popover")
    assert 'value="' in html and 'name="_csrf"' in html
    assert 'href="/apps/new"' not in html
    assert 'action="/a/pages/search"' in html
    assert "data-search-scope-input" in html
    assert "notification-popover" in html
    assert "data-theme-toggle" in html
