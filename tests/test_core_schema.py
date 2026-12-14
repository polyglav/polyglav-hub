from __future__ import annotations

from pathlib import Path

from polyglav_hub.db import connect
from polyglav_hub.migrations import apply_migrations


def test_core_service_tables_and_foreign_keys(tmp_path: Path) -> None:
    connection = connect(tmp_path / "core.sqlite3")
    try:
        apply_migrations(connection)
        names = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type IN ('table', 'index')"
            ).fetchall()
        }
        for table in (
            "comments",
            "comment_mentions",
            "comment_attachments",
            "files",
            "notifications",
            "revisions",
            "trash_entries",
            "search_documents",
            "search_fts",
        ):
            assert table in names
        for index in (
            "comments_target_idx",
            "files_app_idx",
            "comment_attachments_file_idx",
            "notifications_user_idx",
            "revisions_target_idx",
            "trash_app_idx",
            "search_docs_app_idx",
        ):
            assert index in names
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(comments)").fetchall()
        }
        assert {"app_id", "target_type", "target_id", "anchor_json", "parent_id", "deleted_at"} <= columns
        attachment_sql = connection.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'comment_attachments'"
        ).fetchone()["sql"]
        assert "REFERENCES comments(id)" in attachment_sql
        assert "REFERENCES files(id)" in attachment_sql
    finally:
        connection.close()
