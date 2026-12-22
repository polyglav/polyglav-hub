from __future__ import annotations

import re
from pathlib import Path


def test_interactive_demo_is_self_contained_and_covers_current_ui() -> None:
    path = Path("demo/index.html")
    html = path.read_text(encoding="utf-8")
    assert "<title>Polyglav Hub demo</title>" in html
    assert "Demo" in html
    assert "Demo data" not in html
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
        "data-db-title-input",
        "data-chat-title-input",
        "data-action=\"assistant-toggle\"",
        "data-action=\"assistant-scope\"",
        "assistant-scope-group",
        "permission-dialog",
        "confirm-dialog",
        "data-designer",
        "data-kind-form",
        "data-action=\"agent-test\"",
        "data-action=\"chat-permission-review\"",
        "Demo",
    ):
        assert marker in html, marker


def test_interactive_demo_installs_all_core_apps_and_surfaces() -> None:
    html = Path("demo/index.html").read_text(encoding="utf-8")
    for marker in (
        "name: \"Pages\"",
        "name: \"Databases\"",
        "name: \"Polyglav\"",
        "Pages",
        "Databases",
        "Polyglav",
        "Settings",
        "Access",
        "Packages",
        "Trash",
        "Profile",
        "Notifications",
        "Search",
        "Import archive",
        "Edit widgets",
        "Page kinds",
        "Fields and views",
        "Polyglav settings",
        "No chats yet",
        "New record",
        "Backlinks",
        "History",
        "Block comments",
        "Evgenij Myasnikov",
        "Group and private chat messages",
    ):
        assert marker in html, marker


def test_interactive_demo_has_all_overlay_controls() -> None:
    html = Path("demo/index.html").read_text(encoding="utf-8")
    assert html.count("<dialog") >= 2
    for marker in (
        "data-action=\"sign-out\"",
        "data-action=\"assistant-close\"",
        "new-chat",
        "data-action=\"chat-export\"",
        "data-action=\"chat-delete\"",
        "data-action=\"db-open-mode\"",
        "data-action=\"db-export\"",
        "data-action=\"db-archive\"",
        "data-action=\"trash-restore\"",
        "data-action=\"trash-purge\"",
        "data-action=\"notification-read\"",
        "data-action=\"invite-revoke\"",
        "data-action=\"role-delete\"",
        "data-action=\"user-disable\"",
        "data-action=\"app-hide-toggle\"",
        "data-submenu",
        "Open as",
        "data-block-handle",
        "data-block-comment-form",
        "is-drop-before",
    ):
        assert marker in html, marker
