from __future__ import annotations

from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_databases
import polyglav_pages
from polyglav_databases import services, trash
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.search import reindex_app, search_documents
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

CONSUMER = Path(__file__).parent / "fixtures" / "database-consumer"
FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _setup(app, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(
        db,
        [
            str(CONSUMER),
            str(FIXTURE_PACKAGES),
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
        outsider = create_user(db, "out@example.com", "Outsider", "a long password")
        app_row = install_from_catalog(db, owner["id"], "database-consumer-app")
        plain = install_from_catalog(db, owner["id"], "sample-app")
        database = services.create_database(db, app_row["id"], owner["id"], "Recipes")
        services.create_attribute(
            db, app_row["id"], database["id"], "Status", "select",
            key="status", config={"options": ["Draft", "Published"]},
        )
        record = services.create_record(
            db, app_row["id"], database["id"], owner["id"], "Sourdough <loaf>",
            values={"status": "Published"},
        )
    return owner, outsider, app_row, plain, database, record


def test_database_search_indexing_removal_restore_and_reindex(app, db, monkeypatch) -> None:
    owner, _outsider, app_row, _plain, database, record = _setup(app, db, monkeypatch)
    from polyglav_databases import indexing

    with app.app_context(), transaction(db):
        results = search_documents(db, "Sourdough", user_id=owner["id"], app_id=app_row["id"])
        assert results and results[0]["source_type"] == "database_record"
        assert results[0]["source_id"] == record["id"]
        db_results = search_documents(db, "Recipes", user_id=owner["id"], app_id=app_row["id"])
        assert any(item["source_type"] == "database" for item in db_results)
        entry = trash.delete_record(db, app_row["id"], record["id"], owner["id"])
        assert search_documents(db, "Sourdough", user_id=owner["id"], app_id=app_row["id"]) == []
        from polyglav_hub.domain.trash import restore_trash

        restore_trash(db, app_row["id"], entry["id"])
        assert search_documents(db, "Sourdough", user_id=owner["id"], app_id=app_row["id"])
        assert reindex_app(db, app_row["id"]) >= 2
        assert indexing.collect_documents(db, app_row["id"])
        assert database["id"] != app_row["id"]


def test_database_tools_use_trusted_context_and_permissions(app, db, monkeypatch) -> None:
    owner, outsider, app_row, plain, database, record = _setup(app, db, monkeypatch)
    registry = app.extensions["extensions"]
    with app.app_context():
        list_tool = registry.get_active_contribution("tools", "databases.list")["value"]
        schema_tool = registry.get_active_contribution("tools", "databases.schema")["value"]
        query_tool = registry.get_active_contribution("tools", "databases.query")["value"]
        create_tool = registry.get_active_contribution("tools", "databases.create_record")["value"]
        update_tool = registry.get_active_contribution("tools", "databases.update_record")["value"]
        get_tool = registry.get_active_contribution("tools", "databases.get_record")["value"]
        ctx = {"connection": db, "app_id": app_row["id"], "user_id": owner["id"], "request_id": "r1"}
        listed = list_tool["handler"](ctx, {"query": "Rec"})
        assert [item["id"] for item in listed["databases"]] == [database["id"]]
        schema = schema_tool["handler"](ctx, {"database_id": database["id"]})
        assert schema["database"]["title"] == "Recipes"
        found = query_tool["handler"](
            ctx,
            {
                "database_id": database["id"],
                "filters": [{"field": "status", "operator": "is", "value": "Published"}],
                "sorts": [{"field": "title", "direction": "asc"}],
                "limit": 10,
            },
        )
        assert [item["id"] for item in found["records"]] == [record["id"]]
        got = get_tool["handler"](ctx, {"record_id": record["id"]})
        assert got["record"]["title"] == "Sourdough <loaf>"
        created = create_tool["handler"](
            ctx,
            {
                "database_id": database["id"],
                "title": "Cold brew",
                "values": {"status": "Draft"},
            },
        )
        assert created["record"]["title"] == "Cold brew"
        updated = update_tool["handler"](
            ctx,
            {
                "record_id": created["record"]["id"],
                "values": {"status": "Published"},
            },
        )
        assert updated["record"]["values"]["status"] == "Published"
        with pytest.raises(ApiError) as denied:
            list_tool["handler"](
                {**ctx, "user_id": outsider["id"]}, {}
            )
        assert denied.value.status == 403
        with pytest.raises(ApiError) as no_module:
            list_tool["handler"](
                {**ctx, "app_id": plain["id"]}, {}
            )
        assert no_module.value.status == 404
        with pytest.raises(ApiError):
            list_tool["handler"]({"connection": db, "user_id": owner["id"]}, {})
