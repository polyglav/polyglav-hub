from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.api import search as search_api_module
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.search import index_document
from polyglav_hub.domain.users import create_user


def _setup(app: Flask, client: FlaskClient, csrf: str, db):
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    )
    owner = registered.get_json()["data"]["user"]
    with transaction(db):
        outsider = create_user(db, "out@example.com", "Out", "a long password")
        app_one = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages"})
        app_two = install_app(db, outsider["id"], {"key": "databases", "name": "Databases", "slug": "databases"})
        index_document(
            db,
            app_one["id"],
            "page",
            "p1",
            "Secret <b>guide</b>",
            "Find the <script>alert(1)</script> needle",
            "/a/pages/p1",
        )
        index_document(db, app_two["id"], "page", "p2", "Other secret", "needle hidden", "/a/databases/p2")
    return owner, outsider, app_one, app_two


def test_search_api_scopes_access_web_and_pagination(
    app: Flask, client: FlaskClient, csrf: str, db, monkeypatch
) -> None:
    owner, outsider, app_one, app_two = _setup(app, client, csrf, db)
    assert client.get("/api/v1/search?q=needle").status_code == 200
    response = client.get("/api/v1/search?q=needle&scope=global")
    data = response.get_json()["data"]
    assert [item["source_id"] for item in data["results"]] == ["p1"]
    assert data["web_configured"] is False
    assert data["limit"] == 50 and data["offset"] == 0
    app_results = client.get(f"/api/v1/search?q=needle&scope=app&app_id={app_one['id']}").get_json()["data"]
    assert [item["source_id"] for item in app_results["results"]] == ["p1"]
    assert client.get(f"/api/v1/search?q=needle&scope=app&app_id={app_two['id']}").status_code == 403
    assert client.get("/api/v1/search?q=needle&scope=app").status_code == 422
    assert client.get("/api/v1/search?q=needle&scope=bad").status_code == 422
    assert client.get("/api/v1/search?q=needle&limit=x").status_code == 422
    web = client.get("/api/v1/search?q=needle&scope=web").get_json()["data"]
    assert web["results"] == []
    assert web["web_configured"] is False
    app.config["WEB_SEARCH_URL"] = "https://search.example/api"
    monkeypatch.setattr(
        search_api_module,
        "web_search",
        lambda query, **kwargs: [{"title": "Web hit", "snippet": "needle snippet", "url": "https://example.com"}],
    )
    configured = client.get("/api/v1/search?q=needle&scope=web").get_json()["data"]
    assert configured["web_configured"] is True
    assert configured["web_results"] == [
        {"title": "Web hit", "snippet": "needle snippet", "url": "https://example.com"}
    ]
    with transaction(db):
        db.execute(
            "INSERT INTO app_visibility (app_id, user_id, visible, updated_at) VALUES (?, ?, 0, 'now')",
            (app_one["id"], owner["id"]),
        )
    assert client.get("/api/v1/search?q=needle").get_json()["data"]["results"] == []
    outsider_client = app.test_client()
    out_csrf = outsider_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    outsider_client.post(
        "/api/v1/auth/login",
        json={"email": "out@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": out_csrf},
    )
    assert outsider_client.get(f"/api/v1/search?q=needle&scope=app&app_id={app_one['id']}").status_code == 403
    assert outsider_client.get("/api/v1/search?q=needle").get_json()["data"]["results"][0]["source_id"] == "p2"
    assert app.test_client().get("/api/v1/search?q=needle").status_code == 401


def test_search_ui_safe_highlight_scopes_and_web_state(
    app: Flask, client: FlaskClient, csrf: str, db, monkeypatch
) -> None:
    owner, outsider, app_one, app_two = _setup(app, client, csrf, db)
    page = client.get("/search?q=needle")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Secret &lt;b&gt;guide&lt;/b&gt;" in html
    assert "<b>guide</b>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>alert(1)</script>" not in html
    assert "<mark>needle</mark>" in html
    assert "Other secret" not in html
    assert "Pages" in html
    home_html = client.get("/home").get_data(as_text=True)
    assert 'class="popover search-popover"' in home_html
    assert 'action="/search"' in home_html
    assert 'name="scope" value="global"' in home_html
    assert 'class="search-popover-field"' in home_html
    assert '<textarea id="topbar-search-input"' in home_html
    assert 'placeholder="Search ..."' in home_html
    assert 'data-search-input' in home_html
    assert 'search-submit' in home_html
    assert 'search-submit" aria-label="Search" title="Search" disabled' in home_html
    assert 'data-search-scope="app"' not in home_html
    assert 'data-search-scope="global"' in home_html
    assert 'data-search-scope="web"' in home_html
    app_shell = client.get("/a/pages").get_data(as_text=True)
    assert 'action="/a/pages/search"' in app_shell
    assert 'name="scope" value="app"' in app_shell
    assert 'data-search-scope="app"' in app_shell
    assert 'search-scope-button' in app_shell
    app_page = client.get("/a/pages/search?q=needle&scope=app")
    assert app_page.status_code == 200
    assert "This app" in app_page.get_data(as_text=True)
    assert "Search query" not in app_page.get_data(as_text=True)
    assert 'class="search-form-row"' in app_page.get_data(as_text=True)
    assert "Search needle" not in app_page.get_data(as_text=True)
    assert ">Secret" in app_page.get_data(as_text=True)
    unconfigured = client.get("/a/pages/search?scope=web&q=needle").get_data(as_text=True)
    assert "Web search is not configured" in unconfigured
    assert "Enter a query to search" in client.get("/search").get_data(as_text=True)
    assert "No results found" in client.get("/a/pages/search?q=unmatched").get_data(as_text=True)
    outsider_client = app.test_client()
    out_csrf = outsider_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    outsider_client.post(
        "/api/v1/auth/login",
        json={"email": "out@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": out_csrf},
    )
    assert outsider_client.get("/a/pages/search?q=needle").status_code == 403
