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


def test_client_scripts_use_centralized_locale_catalog() -> None:
    import re
    from pathlib import Path

    catalog = load_catalog()
    paths = [
        Path("src/polyglav_hub/static/js/comments.js"),
        Path("src/polyglav_blocks/static/blocks-editor.js"),
        Path("src/polyglav_pages_app/static/pages-editor.js"),
        Path("src/polyglav_databases_app/static/databases-app.js"),
        Path("src/polyglav_databases_app/static/databases-designer.js"),
    ]
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert "loadMessages" in text, path
        keys = set(re.findall(r'\bt\(\s*"([a-z0-9_.]+)"', text))
        assert keys, path
        assert keys <= set(catalog), (path, sorted(keys - set(catalog)))
    raw_messages = (
        "Comment request failed",
        "Block request failed",
        "Page request failed",
        "Enter a number",
        "Remove this view?",
        "Delete this record? It will move to Trash.",
        "Unsaved changes",
    )
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for message in raw_messages:
            assert message not in text, (path, message)


def test_relative_time_formatting_is_localized() -> None:
    from datetime import datetime, timezone
    from polyglav_hub.domain.time_format import format_datetime

    now = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
    assert format_datetime("2026-12-19T11:59:30+00:00", now=now) == "just now"
    assert format_datetime("2026-12-19T11:00:00+00:00", now=now) == "1 hour ago"
    assert format_datetime("2026-12-19T09:00:00+00:00", now=now) == "3 hours ago"
    assert format_datetime("2026-12-20T12:00:00+00:00", now=now) == "in 1 day"
    assert format_datetime("2026-12-19T11:00:00+00:00", "absolute", now=now) == "Dec 19, 2026 11:00"
