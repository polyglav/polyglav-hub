from __future__ import annotations

from flask.testing import FlaskClient


def test_design_tokens_are_served(client: FlaskClient) -> None:
    response = client.get("/static/css/tokens.css")
    assert response.status_code == 200
    css = response.get_data(as_text=True)
    assert '[data-theme="dark"]' in css
    assert "--sidebar-width: 264px" in css
    assert "--danger-bg:" in css
    assert "--success-bg:" in css
    assert "--warning-bg:" in css


def test_base_css_has_accessibility_foundations(client: FlaskClient) -> None:
    response = client.get("/static/css/base.css")
    assert response.status_code == 200
    css = response.get_data(as_text=True)
    assert ":focus-visible" in css
    assert ".skip-link" in css
    assert "prefers-reduced-motion" in css


def test_theme_bootstrap_uses_shared_storage_key(client: FlaskClient) -> None:
    response = client.get("/static/js/theme-init.js")
    assert response.status_code == 200
    script = response.get_data(as_text=True)
    assert "polyglav-hub-theme" in script
    assert "dataset.theme" in script


def test_stylesheets_reference_defined_design_tokens() -> None:
    import re
    from pathlib import Path

    tokens_css = Path("src/polyglav_hub/static/css/tokens.css").read_text(encoding="utf-8")
    defined = set(re.findall(r"(--[a-z0-9-]+)\s*:", tokens_css))
    assert defined
    missing: dict[str, set[str]] = {}
    for path in Path("src").rglob("*.css"):
        text = path.read_text(encoding="utf-8")
        for name in set(re.findall(r"var\((--[a-z0-9-]+)", text)):
            if name not in defined:
                missing.setdefault(name, set()).add(str(path))
    assert missing == {}
