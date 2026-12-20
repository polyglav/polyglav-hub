from __future__ import annotations

from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_databases
import polyglav_pages
from polyglav_databases import queries, services
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

CONSUMER = Path("tests") / "fixtures" / "database-consumer"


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
        app_row = install_from_catalog(db, owner["id"], "database-consumer-app")
    return owner, app_row


def test_database_attributes_records_and_validation(app, db, monkeypatch) -> None:
    owner, app_row = _setup(app, db, monkeypatch)
    with app.app_context(), transaction(db):
        database = services.create_database(db, app_row["id"], owner["id"], "Recipes")
        assert len(services.list_views(db, app_row["id"], database["id"])) == 1
        status = services.create_attribute(
            db, app_row["id"], database["id"], "Status", "select",
            key="status", config={"options": ["Draft", "Review", "Published"]},
        )
        assert status["key"] == "status"
        tags = services.create_attribute(
            db, app_row["id"], database["id"], "Tags", "multi_select",
            key="tags", config={"options": ["a", "b"]},
        )
        owner_attr = services.create_attribute(
            db, app_row["id"], database["id"], "Owner", "text", key="owner"
        )
        date_attr = services.create_attribute(
            db, app_row["id"], database["id"], "Updated", "date", key="updated"
        )
        number_attr = services.create_attribute(
            db, app_row["id"], database["id"], "Score", "number", key="score"
        )
        check_attr = services.create_attribute(
            db, app_row["id"], database["id"], "Done", "checkbox", key="done"
        )
        assert {item["key"] for item in services.list_attributes(db, app_row["id"], database["id"])} == {
            "status", "tags", "owner", "updated", "score", "done"
        }
        with pytest.raises(ApiError) as unknown:
            services.create_record(
                db, app_row["id"], database["id"], owner["id"], "Bad", values={"missing": "x"}
            )
        assert unknown.value.status == 422
        with pytest.raises(ApiError) as bad_option:
            services.create_record(
                db, app_row["id"], database["id"], owner["id"], "Bad",
                values={"status": "Nope"},
            )
        assert bad_option.value.status == 422
        record = services.create_record(
            db,
            app_row["id"],
            database["id"],
            owner["id"],
            "Sourdough",
            values={
                "status": "Published",
                "tags": ["a", "b", "a"],
                "owner": "Mira",
                "updated": "2026-12-17",
                "score": 4.5,
                "done": True,
            },
        )
        assert record["title"] == "Sourdough"
        assert record["values"]["status"] == "Published"
        assert record["values"]["tags"] == ["a", "b"]
        assert record["values"]["done"] is True
        # Select option removal is rejected while used.
        with pytest.raises(ApiError) as conflict:
            services.update_attribute(
                db, app_row["id"], database["id"], status["id"],
                config={"options": ["Draft", "Review"]},
            )
        assert conflict.value.status == 409
        # Type change is rejected while existing values are incompatible.
        with pytest.raises(ApiError) as type_conflict:
            services.update_attribute(
                db, app_row["id"], database["id"], owner_attr["id"], attribute_type="number"
            )
        assert type_conflict.value.status == 409
        updated = services.update_record(
            db, app_row["id"], record["id"], owner["id"],
            values={"owner": "Alex", "status": "Review", "done": False},
        )
        assert updated["values"]["owner"] == "Alex"
        assert updated["values"]["status"] == "Review"
        assert updated["values"]["done"] is False
        # Clearing a scalar removes it.
        cleared = services.update_record(
            db, app_row["id"], record["id"], owner["id"], values={"score": None}
        )
        assert "score" not in cleared["values"]
        # Date validation
        with pytest.raises(ApiError) as bad_date:
            services.update_record(
                db, app_row["id"], record["id"], owner["id"], values={"updated": "2026-13-40"}
            )
        assert bad_date.value.status == 422
        history = db.execute("SELECT COUNT(*) FROM revisions WHERE app_id = ? AND target_type = 'databases.record'", (app_row["id"],)).fetchone()[0]
        assert history >= 3
        assert tags["id"] and date_attr["id"] and number_attr["id"] and check_attr["id"]


def test_relations_queries_views_and_csv(app, db, monkeypatch) -> None:
    owner, app_row = _setup(app, db, monkeypatch)
    with app.app_context(), transaction(db):
        recipes = services.create_database(db, app_row["id"], owner["id"], "Recipes")
        ingredients = services.create_database(db, app_row["id"], owner["id"], "Ingredients")
        status = services.create_attribute(
            db, app_row["id"], recipes["id"], "Status", "select", key="status",
            config={"options": ["Draft", "Review", "Published"]},
        )
        date_attr = services.create_attribute(
            db, app_row["id"], recipes["id"], "Updated", "date", key="updated"
        )
        number_attr = services.create_attribute(
            db, app_row["id"], recipes["id"], "Score", "number", key="score"
        )
        relation = services.create_attribute(
            db, app_row["id"], recipes["id"], "Ingredients", "relation", key="ingredients",
            config={"database_id": ingredients["id"], "multiple": True},
        )
        salt = services.create_record(
            db, app_row["id"], ingredients["id"], owner["id"], "Salt"
        )
        flour = services.create_record(
            db, app_row["id"], ingredients["id"], owner["id"], "Flour"
        )
        one = services.create_record(
            db, app_row["id"], recipes["id"], owner["id"], "Bread",
            values={
                "status": "Published", "updated": "2026-12-10", "score": 5,
                "ingredients": [flour["id"], salt["id"]],
            },
        )
        two = services.create_record(
            db, app_row["id"], recipes["id"], owner["id"], "Soup",
            values={"status": "Draft", "updated": "2026-12-12", "score": 3, "ingredients": [salt["id"]]},
        )
        assert one["values"]["ingredients"][0]["title"] == "Flour"
        with pytest.raises(ApiError) as bad_relation:
            services.create_record(
                db, app_row["id"], recipes["id"], owner["id"], "Bad",
                values={"ingredients": [one["id"]]},
            )
        assert bad_relation.value.status == 422
        # Views validate configuration.
        with pytest.raises(ApiError):
            services.create_view(db, app_row["id"], recipes["id"], "Bad board", "board")
        board = services.create_view(
            db, app_row["id"], recipes["id"], "By status", "board",
            config={"group_by": "status", "filters": [{"field": "status", "operator": "is_not", "value": "Draft"}]},
        )
        calendar = services.create_view(
            db, app_row["id"], recipes["id"], "Calendar", "calendar",
            config={"date_field": "updated", "open_mode": "center"},
        )
        gallery = services.create_view(
            db, app_row["id"], recipes["id"], "Gallery", "gallery",
            config={"fields": ["status", "updated"]},
        )
        listed = services.create_view(db, app_row["id"], recipes["id"], "List", "list")
        title_only = services.create_view(
            db, app_row["id"], recipes["id"], "Title only", "table",
            config={"fields": ["title"], "field_order": ["score", "status"]},
        )
        assert board["config"]["group_by"] == "status"
        assert calendar["config"]["open_mode"] == "center"
        assert gallery["config"]["filters"] == [] and listed["id"]
        assert title_only["config"]["fields"] == ["title"]
        assert title_only["config"]["field_order"] == ["score", "status"]
        result = queries.query_records(
            db, app_row["id"], recipes["id"], owner["id"], view_id=board["id"]
        )
        assert [item["title"] for item in result["records"]] == ["Bread"]
        result = queries.query_records(
            db, app_row["id"], recipes["id"], owner["id"],
            filters=[
                {"field": "score", "operator": "greater_than_or_equal", "value": 4},
                {"field": "ingredients", "operator": "has_record", "value": salt["id"]},
            ],
            sorts=[{"field": "updated", "direction": "desc"}],
        )
        assert [item["title"] for item in result["records"]] == ["Bread"]
        result = queries.query_records(
            db, app_row["id"], recipes["id"], owner["id"],
            filters=[{"field": "title", "operator": "contains", "value": "sou"}],
        )
        assert [item["title"] for item in result["records"]] == ["Soup"]
        result = queries.query_records(
            db, app_row["id"], recipes["id"], owner["id"],
            sorts=[{"field": "title", "direction": "asc"}],
        )
        assert [item["title"] for item in result["records"]] == ["Bread", "Soup"]
        csv_text = queries.export_csv(
            db, app_row["id"], recipes["id"], owner["id"], view_id=board["id"]
        )
        lines = csv_text.splitlines()
        assert lines[0] == "Title,Status,Updated,Score,Ingredients"
        assert "Bread,Published,2026-12-10,5,Flour; Salt" in lines[1]
        assert len(lines) == 2
        last_view = [view for view in services.list_views(db, app_row["id"], recipes["id"]) if view["id"] == listed["id"]][0]
        assert last_view["id"]
        # Deleting every view except one is allowed, last is protected.
        for view in services.list_views(db, app_row["id"], recipes["id"]):
            if view["id"] != listed["id"]:
                services.delete_view(db, app_row["id"], recipes["id"], view["id"])
        with pytest.raises(ApiError) as last:
            services.delete_view(db, app_row["id"], recipes["id"], listed["id"])
        assert last.value.status == 409
