from __future__ import annotations

from flask import Flask, render_template_string
from flask.testing import FlaskClient

from polyglav_hub.i18n import load_catalog, t


def test_catalog_and_translation(client: FlaskClient) -> None:
    catalog = load_catalog()
    assert catalog["app.name"] == "Polyglav Hub"
    assert t("app.name") == "Polyglav Hub"
    assert t("missing.key") == "missing.key"
    response = client.get("/locale/en.json")
    assert response.status_code == 200
    assert response.get_json()["nav.home"] == "Home"
    assert client.get("/locale/de.json").status_code == 404


def test_icons_and_logo_render(app: Flask) -> None:
    with app.app_context():
        html = render_template_string(
            '{% from "components/icons.html" import icon %}'
            '{% from "components/logo.html" import logo %}'
            '{{ icon("home", 20) }}{{ logo(24) }}'
        )
    assert html.count("<svg") == 2
    assert 'aria-hidden="true"' in html
    assert "brand-logo" in html
