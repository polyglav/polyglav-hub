from __future__ import annotations

from pathlib import Path

from jinja2 import ChoiceLoader, Environment, FileSystemLoader

import polyglav_blocks
from polyglav_hub.extensions.context import ExtensionContext, ExtensionRegistry
from polyglav_hub.extensions.templates import PackageTemplateLoader

KERNEL_TEMPLATES = Path("src") / "polyglav_hub" / "templates"


def test_blocks_editor_template_and_assets_load_from_package() -> None:
    root = Path(polyglav_blocks.__file__).parent
    registry = ExtensionRegistry()
    from polyglav_blocks.entry import register

    register(ExtensionContext(registry, "blocks"))
    env = Environment(
        loader=ChoiceLoader(
            [FileSystemLoader(str(KERNEL_TEMPLATES)), PackageTemplateLoader(registry)]
        ),
        autoescape=True,
    )
    env.globals["t"] = lambda key, **kwargs: key
    template = env.get_template("blocks/editor.html")
    html = template.module.block_editor(
        "app-1",
        "test.container",
        "doc-1",
        [
            {
                "id": "b1",
                "type": "task",
                "text": "Todo <x>",
                "properties": {"checked": True},
            }
        ],
        can_write=True,
        csrf="token",
        block_types=[
            {"key": "paragraph", "label": "Paragraph"},
            {"key": "heading", "label": "Heading"},
            {"key": "task", "label": "Todo"},
            {"key": "page_link", "label": "Page link"},
            {"key": "file", "label": "File"},
            {"key": "image", "label": "Image"},
        ],
        block_comments=True,
        comment_counts={"b1": 2},
        page_link_options=[{"id": "p2", "title": "Target", "url": "/a/pages/pages/p2"}],
    )
    assert "data-block-editor" in html
    assert 'contenteditable="true"' in html
    assert "Todo &lt;x&gt;" in html
    assert "data-block-task" in html
    assert "checked" in html
    assert "data-block-insert" in html
    assert "data-block-handle" in html
    assert "data-block-menu" in html
    assert "data-block-comment" in html
    assert "block-comment-count" in html
    assert "data-block-draft" not in html
    assert "data-slash-menu" in html
    assert "data-slash-type=\"heading\"" in html
    assert "blocks.heading 3" in html
    assert "data-page-picker" in html
    assert "Target" in html
    assert "data-block-delete" not in html
    empty_html = template.module.block_editor(
        "app-1", "test.container", "doc-2", [], can_write=True, csrf="token",
        block_types=[{"key": "paragraph", "label": "Paragraph"}],
    )
    assert "data-block-draft-text" in empty_html
    assert "blocks.empty_placeholder" in empty_html
    assert "data-block-add" not in empty_html
    readonly_html = template.module.block_editor(
        "app-1", "test.container", "doc-3", [], can_write=False, csrf="token",
        block_types=[{"key": "paragraph", "label": "Paragraph"}],
    )
    assert "data-block-draft" not in readonly_html
    assert "data-block-empty" in readonly_html
    assert "blocks.empty" in readonly_html
    js = (root / "static" / "blocks-editor.js").read_text(encoding="utf-8")
    for marker in (
        "dragstart",
        "dragover",
        "drop",
        "data-block-task",
        "reorder",
        "initBlockEditors",
        "contentEditable",
        "data-slash-type",
        "markdownShortcuts",
        "data-page-id",
        "data-block-comment",
        "blocks:comment",
        "data-block-draft-text",
        "data-block-turn-type",
        "openSlashFor",
        "is-slash-open",
        "filterSlash(query)",
        "blocks:created",
        "blocks:updated",
        "blocks:task-toggled",
        "blocks:deleted",
        "blocks:reordered",
    ):
        assert marker in js
    css = (root / "static" / "blocks.css").read_text(encoding="utf-8")
    for marker in (
        "prefers-reduced-motion",
        ".kb-heading-1",
        ".kb-block-quote",
        ".kb-block-callout",
        ".kb-code",
        ".kb-divider",
        ".kb-image",
        ".kb-slash",
        ".is-drop-before",
        ".kb-block-draft",
        ".kb-block-submenu",
        ".kb-editor-status:has([data-block-status]:empty)",
    ):
        assert marker in css
