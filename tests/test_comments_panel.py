from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

ROOT = Path(__file__).parents[1] / "src" / "polyglav_hub"


def test_comments_panel_renders_reply_edit_moderation_and_attachment_controls() -> None:
    env = Environment(
        loader=FileSystemLoader(str(ROOT / "templates")),
        autoescape=True,
    )
    env.globals.update(
        t=lambda key, **kwargs: key,
        csrf_token=lambda: "token",
        current_user=lambda: {"id": "u1", "display_name": "Owner"},
        format_time=lambda value, style="relative": value,
    )
    template = env.get_template("components/comments_panel.html")
    comments = [
        {
            "id": "c1",
            "parent_id": None,
            "author": {"display_name": "Owner <x>"},
            "author_id": "u1",
            "status": "open",
            "body": "<script>alert(1)</script>",
            "created_at": "2026-12-16T00:00:00+00:00",
            "attachments": [{"id": "f1", "filename": "<file.txt>"}],
        }
    ]
    html = template.module.comments_panel(
        "app1",
        comments,
        "pages.page",
        "p1",
        True,
        False,
        [{"email": "member@example.com", "display_name": "Member <script>"}],
        [{"title": "Page <title>"}],
    )
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;file.txt&gt;" in html
    assert "comment-composer-rich" in html
    assert "comment-input-row" in html
    assert "comment-avatar" in html
    assert "data-comment-input" in html
    assert "data-comment-input" in html and "placeholder" in html
    assert "data-comment-attach" in html
    assert "data-comment-file" in html and "multiple" in html
    assert "data-comment-chips" in html
    assert "data-comment-send" in html and "disabled" in html
    assert "data-comment-edit-toggle" in html
    assert "data-comment-edit-form hidden" in html
    assert "comment-reply-box" not in html
    assert html.count("data-comment-form") == 1
    assert "data-comment-reply-id" in html
    assert "data-comment-reply-target" in html
    assert 'data-reply-id="c1"' in html
    assert 'data-reply-author="Owner &lt;x&gt;"' in html
    reply_at = html.index("data-comment-reply")
    resolve_at = html.index("data-comment-resolve")
    edit_at = html.index("data-comment-edit-toggle")
    delete_at = html.index("data-comment-delete")
    assert reply_at < resolve_at < edit_at < delete_at
    assert 'name="parent_id"' in html
    assert "data-comment-detach" in html
    assert "data-mention-value=\"@member@example.com\"" in html
    assert "Member &lt;script&gt;" in html
    assert "Page &lt;title&gt;" in html
    assert 'role="status"' in html
    js = (ROOT / "static" / "js" / "comments.js").read_text(encoding="utf-8")
    for marker in (
        "data-comment-edit-form",
        "data-comment-reply",
        "data-comment-reply-id",
        "data-comment-reply-cancel",
        "selectReply",
        "PATCH",
        "attachments/",
        "data-comments-status",
        "aria-expanded",
        "draftFiles",
        "data-comment-attach",
        "data-comment-file",
        "data-comment-send",
        "FormData",
        "data-mention-value",
    ):
        assert marker in js
