from __future__ import annotations

import re
from pathlib import Path


def test_interactive_demo_is_self_contained_and_covers_current_ui() -> None:
    path = Path("demo/index.html")
    html = path.read_text(encoding="utf-8")
    assert "<title>Polyglav Hub demo</title>" in html
    assert "Demo data" in html
    assert not re.search(r"https?://", html)
    assert "<script src=" not in html
    assert not re.search(r"<link[^>]+rel=[\"']stylesheet", html)
    for marker in (
        "search-popover",
        "search-scope-button",
        "data-search-input",
        "syncDemoSearchSubmit",
        "notification-scope",
        "data-view-quick-type",
        "trigger-badge",
        "db-field-manager-popover",
        "toggle-field",
        "add-block",
        "comment-reply",
        "db-peek-backdrop",
        "data-open-full-page",
        "inline-title-heading",
        "data-page-title-input",
        "Demo data",
    ):
        assert marker in html
