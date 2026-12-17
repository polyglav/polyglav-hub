from __future__ import annotations

from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_databases
import polyglav_pages
import polyglav_pages_app
from polyglav_databases import references, services
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_pages import services as pages
from polyglav_pages.trash import delete_page

CONSUMER = Path(__file__).parent / "fixtures" / "database-consumer"


def _setup(app, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(
        db,
        [
            str(CONSUMER),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
            str(Path(polyglav_pages_app.__file__).parent),
            str(Path(polyglav_databases.__file__).parent),
        ],
        kernel_version="0.8.0",
    )["errors"] == []
    with app.app_context():
        load_extensions(app)
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        member = create_user(db, "member@example.com", "Member", "a long password")
        database_app = install_from_catalog(db, owner["id"], "database-consumer-app")
        pages_app = install_from_catalog(db, owner["id"], "pages")
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (database_app["id"], member["id"]),
        )
        page = pages.create_page(db, pages_app["id"], owner["id"], "Target page")
    return owner, member, database_app, pages_app, page


def test_cross_app_page_references_require_both_apps_and_hide_unavailable(app, db, monkeypatch) -> None:
    owner, member, database_app, pages_app, page = _setup(app, db, monkeypatch)
    with app.app_context(), transaction(db):
        database = services.create_database(
            db, database_app["id"], owner["id"], "Links"
        )
        attr = services.create_attribute(
            db,
            database_app["id"],
            database["id"],
            "Page",
            "page_reference",
            key="page",
        )
        record = services.create_record(
            db,
            database_app["id"],
            database["id"],
            owner["id"],
            "Linked recipe",
            values={"page": [{"app_id": pages_app["id"], "page_id": page["id"]}]},
        )
        ref = record["values"]["page"][0]
        assert ref["unavailable"] is False
        assert ref["title"] == "Target page"
        assert ref["url"] == f"/a/pages/pages/{page['id']}"
        options = references.list_accessible_pages(db, owner["id"])
        assert any(item["page_id"] == page["id"] for item in options)
        member_options = references.list_accessible_pages(db, member["id"])
        assert all(item["page_id"] != page["id"] for item in member_options)
        # A database app member without access to the Pages app sees only unavailable.
        hidden = services.get_record(
            db, database_app["id"], record["id"], member["id"]
        )
        assert hidden["values"]["page"] == [{"unavailable": True}]
        # Writing a new reference requires target access.
        with pytest.raises(ApiError) as forbidden:
            services.create_record(
                db,
                database_app["id"],
                database["id"],
                member["id"],
                "Forbidden",
                values={"page": [{"app_id": pages_app["id"], "page_id": page["id"]}]},
            )
        assert forbidden.value.status == 422
        # Reveal target access to the member.
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'guest', 'now', 'now')",
            (pages_app["id"], member["id"]),
        )
        visible = services.get_record(
            db, database_app["id"], record["id"], member["id"]
        )
        assert visible["values"]["page"][0]["title"] == "Target page"
        # Trashing target page makes the reference unavailable without erroring.
        delete_page(db, pages_app["id"], page["id"], owner["id"])
        gone = services.get_record(
            db, database_app["id"], record["id"], owner["id"]
        )
        assert gone["values"]["page"] == [{"unavailable": True}]
        assert attr["key"] == "page"
