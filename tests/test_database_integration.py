from __future__ import annotations

from pathlib import Path

import polyglav_blocks
import polyglav_databases
import polyglav_pages
from polyglav_databases import queries, services, trash
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.comments import create_comment, list_comments
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

CONSUMER = Path(__file__).parent / "fixtures" / "database-consumer"


def test_database_module_integration_across_services(app, db, monkeypatch) -> None:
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
    with app.app_context(), transaction(db):
        target = services.create_database(db, app_row["id"], owner["id"], "Target")
        source = services.create_database(db, app_row["id"], owner["id"], "Source")
        relation = services.create_attribute(
            db, app_row["id"], source["id"], "Target", "relation", key="target",
            config={"database_id": target["id"]},
        )
        services.create_attribute(
            db, app_row["id"], source["id"], "Status", "select", key="status",
            config={"options": ["Draft", "Ready"]},
        )
        target_record = services.create_record(
            db, app_row["id"], target["id"], owner["id"], "Target record"
        )
        source_record = services.create_record(
            db, app_row["id"], source["id"], owner["id"], "Source record",
            values={"target": [target_record["id"]], "status": "Ready"},
        )
        services.create_view(
            db, app_row["id"], source["id"], "Ready", "table",
            config={
                "filters": [{"field": "status", "operator": "is", "value": "Ready"}],
                "sorts": [{"field": "title", "direction": "asc"}],
            },
        )
        view = services.list_views(db, app_row["id"], source["id"])[-1]
        create_comment(
            db, app_row["id"], owner["id"], "databases.record", source_record["id"],
            "Integration comment", anchor={"field": "status"},
        )
        assert list_comments(
            db, app_row["id"], "databases.record", source_record["id"], actor_id=owner["id"]
        )
        found = queries.query_records(
            db, app_row["id"], source["id"], owner["id"], view_id=view["id"]
        )
        assert found["records"][0]["title"] == "Source record"
        assert found["records"][0]["values"]["target"][0]["title"] == "Target record"
        csv_text = queries.export_csv(
            db, app_row["id"], source["id"], owner["id"], view_id=view["id"]
        )
        assert "Source record,Target record,Ready" in csv_text
        entry = trash.delete_record(db, app_row["id"], source_record["id"], owner["id"])
        assert entry["entity_type"] == "databases.record"
        assert relation["config"]["database_id"] == target["id"]
