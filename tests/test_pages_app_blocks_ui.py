from __future__ import annotations

from pathlib import Path

import polyglav_pages_app

ROOT = Path(polyglav_pages_app.__file__).parent
BLOCKS = Path(__file__).parents[1] / "src" / "polyglav_blocks"


def test_pages_editor_integrates_accessible_drag_keyboard_and_task_controls() -> None:
    page_script = (ROOT / "static" / "pages-editor.js").read_text(encoding="utf-8")
    for marker in ("blocksEditorUrl", "initBlockEditors", "data-page-field", "data-block-status"):
        assert marker in page_script
    block_script = (BLOCKS / "static" / "blocks-editor.js").read_text(encoding="utf-8")
    for marker in (
        "dragstart",
        "dragover",
        "drop",
        "reorder",
        "data-block-task",
        "is-dragging",
        "altKey",
        "ArrowUp",
        "ArrowDown",
        "contentEditable",
        "data-block-handle",
        "focusContent",
        "is-drop-before",
    ):
        assert marker in block_script
    css = (BLOCKS / "static" / "blocks.css").read_text(encoding="utf-8")
    for marker in ("is-dragging", "is-drop-before", "kb-todo", "prefers-reduced-motion"):
        assert marker in css
    template = (ROOT / "templates" / "editor.html").read_text(encoding="utf-8")
    assert "block_editor" in template
    assert "/a/{{ app['slug'] }}/packages/blocks/static/blocks-editor.js" in template
    assert "/a/{{ app['slug'] }}/packages/pages-app/static/pages-editor.js" in template
