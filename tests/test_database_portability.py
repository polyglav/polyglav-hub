from __future__ import annotations

import io
import zipfile
from pathlib import Path

import polyglav_blocks
import polyglav_databases
import polyglav_pages
import polyglav_pages_app
from polyglav_databases import services
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.comments import create_comment
from polyglav_hub.domain.uninstall import uninstall_app
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_pages import services as pages

CONSUMER = Path(__file__).parent / "fixtures" / "database-consumer"


def _setup(app, client, db, monkeypatch):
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
        kernel_version="0.9.0",
    )["errors"] == []
    with app.app_context():
        load_extensions(app)
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    owner = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["user"]
    with transaction(db):
        app_row = install_from_catalog(db, owner["id"], "database-consumer-app")
        pages_app = install_from_catalog(db, owner["id"], "pages")
        page = pages.create_page(db, pages_app["id"], owner["id"], "Linked page")
    return owner, app_row, pages_app, page, csrf


def test_database_archive_roundtrip_remaps_ids_relations_and_views(app, client, db, monkeypatch) -> None:
    owner, app_row, pages_app, page, csrf = _setup(app, client, db, monkeypatch)
    with app.app_context(), transaction(db):
        recipes = services.create_database(db, app_row["id"], owner["id"], "Recipes")
        ingredients = services.create_database(db, app_row["id"], owner["id"], "Ingredients")
        status = services.create_attribute(
            db, app_row["id"], recipes["id"], "Status", "select",
            key="status", config={"options": ["Draft", "Published"]},
        )
        relation = services.create_attribute(
            db, app_row["id"], recipes["id"], "Ingredients", "relation",
            key="ingredients", config={"database_id": ingredients["id"], "multiple": True},
        )
        page_ref = services.create_attribute(
            db, app_row["id"], recipes["id"], "Page", "page_reference", key="page"
        )
        flour = services.create_record(
            db, app_row["id"], ingredients["id"], owner["id"], "Flour"
        )
        record = services.create_record(
            db, app_row["id"], recipes["id"], owner["id"], "Bread",
            values={
                "status": "Published",
                "ingredients": [flour["id"]],
                "page": [{"app_id": pages_app["id"], "page_id": page["id"]}],
            },
        )
        view = services.create_view(
            db,
            app_row["id"],
            recipes["id"],
            "Published",
            "table",
            config={
                "fields": ["status", "ingredients"],
                "filters": [
                    {"field": "status", "operator": "is", "value": "Published"},
                    {"field": "ingredients", "operator": "has_record", "value": flour["id"]},
                ],
                "sorts": [{"field": "title", "direction": "asc"}],
            },
        )
        comment = create_comment(
            db, app_row["id"], owner["id"], "databases.record", record["id"],
            "Archive note", anchor={"field": "status"},
        )
        # Trigger a second record revision.
        services.update_record(
            db, app_row["id"], record["id"], owner["id"], values={"status": "Draft"}
        )
        services.update_record(
            db, app_row["id"], record["id"], owner["id"], values={"status": "Published"}
        )
    exported = client.get(f"/api/v1/apps/{app_row['id']}/export")
    assert exported.status_code == 200
    archive = exported.data
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        import json
        data = json.loads(bundle.read("data.json"))
        payload = data["extensions"]["databases.data"]
        assert len(payload["databases"]) == 2
        assert payload["external_references"]
        assert payload["relations"]
    with app.app_context(), transaction(db):
        result = uninstall_app(
            db,
            app_row["id"],
            owner["id"],
            confirm_slug="database-consumer-app",
            archive_confirmed=True,
        )
        assert result["ok"] is True
        for table in (
            "database_page_references", "database_relations", "database_records",
            "database_views", "database_attributes", "databases",
        ):
            assert db.execute(f"SELECT COUNT(*) FROM {table} WHERE app_id = ?", (app_row["id"],)).fetchone()[0] == 0
    imported = client.post(
        "/api/v1/apps/import",
        data={"file": (io.BytesIO(archive), "databases.zip")},
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert imported.status_code == 201, imported.get_json()
    new_app_id = imported.get_json()["data"]["app"]["id"]
    assert new_app_id != app_row["id"]
    with app.app_context():
        databases = services.list_databases(db, new_app_id)
        new_recipes = next(item for item in databases if item["title"] == "Recipes")
        new_ingredients = next(item for item in databases if item["title"] == "Ingredients")
        assert new_recipes["id"] != recipes["id"]
        assert new_ingredients["id"] != ingredients["id"]
        attrs = services.list_attributes(db, new_app_id, new_recipes["id"])
        new_relation = next(item for item in attrs if item["key"] == "ingredients")
        assert new_relation["config"]["database_id"] == new_ingredients["id"]
        records = services.load_raw_records(db, new_app_id, new_recipes["id"])
        new_record = records[0]
        assert new_record["title"] == "Bread"
        assert new_record["id"] != record["id"]
        new_flour = services.load_raw_records(db, new_app_id, new_ingredients["id"])[0]
        assert new_flour["id"] != flour["id"]
        public = services.get_record(db, new_app_id, new_record["id"], owner["id"])
        related = public["values"]["ingredients"][0]
        assert related["id"] == new_flour["id"]
        assert related["title"] == "Flour"
        page_resolved = public["values"]["page"][0]
        assert page_resolved["title"] == "Linked page"
        views = services.list_views(db, new_app_id, new_recipes["id"])
        new_view = next(item for item in views if item["name"] == "Published")
        assert new_view["config"]["filters"][1]["value"] == new_flour["id"]
        assert new_view["config"]["fields"] == ["status", "ingredients"]
        query_result = services.__dict__  # keep module reference for clarity
        from polyglav_databases.queries import query_records

        found = query_records(
            db, new_app_id, new_recipes["id"], owner["id"], view_id=new_view["id"]
        )
        assert [item["id"] for item in found["records"]] == [new_record["id"]]
        comments = db.execute(
            "SELECT id, target_id, anchor_json FROM comments WHERE app_id = ? AND target_type = 'databases.record'",
            (new_app_id,),
        ).fetchall()
        assert len(comments) == 1
        assert comments[0]["target_id"] == new_record["id"]
        assert comments[0]["id"] != comment["id"]
        revisions = db.execute(
            "SELECT target_id, data_json FROM revisions WHERE app_id = ? AND target_type = 'databases.record'",
            (new_app_id,),
        ).fetchall()
        bread_revisions = [row for row in revisions if row["target_id"] == new_record["id"]]
        assert len(bread_revisions) == 3
        assert any(new_flour["id"] in row["data_json"] for row in bread_revisions)
        assert any(row["target_id"] == new_flour["id"] for row in revisions)
        assert new_view["id"] != view["id"]
