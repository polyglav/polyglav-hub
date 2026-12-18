from __future__ import annotations

from pathlib import Path

import polyglav_blocks
import polyglav_databases
import polyglav_pages
from polyglav_databases import services, trash
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.comments import create_comment, list_comments
from polyglav_hub.domain.notifications import list_notifications
from polyglav_hub.domain.revisions import list_revisions, restore_revision
from polyglav_hub.domain.trash import list_trash, purge_trash, restore_trash
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

CONSUMER = Path(__file__).parent / "fixtures" / "database-consumer"


def _setup(app, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(
        db,
        [
            str(CONSUMER),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
            str(Path(polyglav_databases.__file__).parent),
        ],
        kernel_version="0.9.0",
    )["errors"] == []
    with app.app_context():
        load_extensions(app)
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        member = create_user(db, "member@example.com", "Member", "a long password")
        app_row = install_from_catalog(db, owner["id"], "database-consumer-app")
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_row["id"], member["id"]),
        )
    return owner, member, app_row


def test_record_comments_revisions_and_restore(app, db, monkeypatch) -> None:
    owner, member, app_row = _setup(app, db, monkeypatch)
    with app.app_context(), transaction(db):
        database = services.create_database(db, app_row["id"], owner["id"], "Recipes")
        services.create_attribute(
            db, app_row["id"], database["id"], "Status", "select",
            key="status", config={"options": ["Draft", "Published"]},
        )
        record = services.create_record(
            db, app_row["id"], database["id"], owner["id"], "Bread",
            values={"status": "Draft"},
        )
        comment = create_comment(
            db, app_row["id"], owner["id"], "databases.record", record["id"],
            "Mention @member@example.com", anchor={"field": "status"},
        )
        assert comment["anchor"] == {"field": "status"}
        assert list_comments(db, app_row["id"], "databases.record", record["id"], actor_id=owner["id"])[0]["id"] == comment["id"]
        assert list_notifications(db, member["id"])[0]["type"] == "comment.mention"
        updated = services.update_record(
            db, app_row["id"], record["id"], owner["id"],
            title="Bread v2", values={"status": "Published"},
        )
        assert updated["title"] == "Bread v2"
        history = list_revisions(db, app_row["id"], "databases.record", record["id"])
        assert len(history) == 2
        first = history[-1]
        restored = restore_revision(
            db, app_row["id"], first["id"], actor_id=owner["id"]
        )
        assert restored["restored"] is True
        current = services.get_record(db, app_row["id"], record["id"], owner["id"])
        assert current["title"] == "Bread"
        assert current["values"]["status"] == "Draft"
        assert len(list_revisions(db, app_row["id"], "databases.record", record["id"])) == 3
        # Restore history entry recorded pre-restore current state and remains recoverable.
        pre = list_revisions(db, app_row["id"], "databases.record", record["id"])[0]
        assert pre["reason"] == "before restore"
        restore_revision(db, app_row["id"], pre["id"], actor_id=owner["id"])
        assert services.get_record(db, app_row["id"], record["id"], owner["id"])["title"] == "Bread v2"


def test_database_and_record_trash_restore_and_purge(app, db, monkeypatch) -> None:
    owner, _member, app_row = _setup(app, db, monkeypatch)
    with app.app_context(), transaction(db):
        database = services.create_database(db, app_row["id"], owner["id"], "Recipes")
        services.create_attribute(
            db, app_row["id"], database["id"], "Status", "select",
            key="status", config={"options": ["Draft", "Published"]},
        )
        record = services.create_record(
            db, app_row["id"], database["id"], owner["id"], "Bread",
            values={"status": "Draft"},
        )
        one = trash.delete_record(db, app_row["id"], record["id"], owner["id"])
        assert one["entity_type"] == "databases.record"
        assert services.get_record_row(db, app_row["id"], record["id"]) is None
        restore_trash(db, app_row["id"], one["id"])
        assert services.get_record_row(db, app_row["id"], record["id"]) is not None
        deleted_db = trash.delete_database(db, app_row["id"], database["id"], owner["id"])
        assert deleted_db["entity_type"] == "databases.database"
        assert services.get_database(db, app_row["id"], database["id"]) is None
        assert services.get_record_row(db, app_row["id"], record["id"]) is None
        restore_trash(db, app_row["id"], deleted_db["id"])
        assert services.get_database(db, app_row["id"], database["id"]) is not None
        assert services.get_record_row(db, app_row["id"], record["id"]) is not None
        deleted_again = trash.delete_database(db, app_row["id"], database["id"], owner["id"])
        purge_trash(db, app_row["id"], deleted_again["id"])
        assert db.execute(
            "SELECT COUNT(*) FROM databases WHERE app_id = ? AND id = ?",
            (app_row["id"], database["id"]),
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM database_records WHERE app_id = ? AND database_id = ?",
            (app_row["id"], database["id"]),
        ).fetchone()[0] == 0
        assert db.execute(
            "SELECT COUNT(*) FROM database_attributes WHERE app_id = ? AND database_id = ?",
            (app_row["id"], database["id"]),
        ).fetchone()[0] == 0
        assert list_trash(db, app_row["id"]) == []
