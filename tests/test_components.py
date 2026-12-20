from __future__ import annotations

from flask.testing import FlaskClient


def test_component_css_and_client_script_are_served(client: FlaskClient) -> None:
    css = client.get("/static/css/components.css")
    assert css.status_code == 200
    text = css.get_data(as_text=True)
    for selector in (".button", ".form", ".card", ".badge", ".table", ".tab", ".empty-state", ".menu", ".dialog", ".card-grid", ".app-card-header", ".app-card-tag", ".app-card-action"):
        assert selector in text
    assert ".icon-button-primary" not in text
    base_css = client.get("/static/css/base.css").get_data(as_text=True)
    assert "[hidden]" in base_css and "display: none !important" in base_css
    script = client.get("/static/js/app.js")
    assert script.status_code == 200
    js = script.get_data(as_text=True)
    assert "data-theme-toggle" in js
    assert "data-popover" in js
    assert "data-sidebar-toggle" in js
    assert "data-confirm" in js
    assert "data-search-scope" in js
    assert "data-search-scope-input" in js
    assert "data-search-input" in js
    assert "resizeSearchInput" in js
    assert "syncSearchSubmit" in js
    assert 'button.classList.toggle("button-primary"' not in js
    assert "data-icon-choice" in js
    assert "data-icon-picker-input" in js
    assert "window.confirm" not in js
    assert 'import { loadMessages' in js


def test_base_shell_has_focus_dialog_and_external_module(client: FlaskClient) -> None:
    response = client.get("/missing-page")
    html = response.get_data(as_text=True)
    assert '<dialog class="dialog" id="confirm-dialog"' in html
    assert 'data-confirm-cancel' in html
    assert 'type="module"' in html
    assert "window.confirm" not in html
    assert "<script>" not in html
