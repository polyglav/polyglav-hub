from __future__ import annotations

from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_databases
import polyglav_pages
from polyglav_databases import services
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

CONSUMER = Path("tests") / "fixtures" / "database-consumer"


def test_datetime_and_range_fields_validate_values(app, db, monkeypatch) -> None:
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
    with app.app_context(), transaction(db):
        owner = create_user(db, "ranges@example.com", "Ranges", "a long password")
        app_row = install_from_catalog(db, owner["id"], "database-consumer-app")
        database = services.create_database(db, app_row["id"], owner["id"], "Meetings")
        for name, key, kind in (
            ("Starts", "starts", "datetime"),
            ("Days", "days", "date_range"),
            ("Window", "window", "datetime_range"),
        ):
            services.create_attribute(db, app_row["id"], database["id"], name, kind, key=key)
        record = services.create_record(
            db,
            app_row["id"],
            database["id"],
            owner["id"],
            "Kickoff",
            values={
                "starts": "2026-12-26T10:00:00+01:00",
                "days": {"start": "2026-12-26", "end": "2026-12-27"},
                "window": {
                    "start": "2026-12-26T10:00:00+01:00",
                    "end": "2026-12-26T11:00:00+01:00",
                    "timezone": "Europe/Berlin",
                },
            },
        )
        assert record["values"]["window"]["timezone"] == "Europe/Berlin"
        with pytest.raises(ApiError):
            services.create_record(
                db,
                app_row["id"],
                database["id"],
                owner["id"],
                "Bad",
                values={"days": {"start": "2026-12-28", "end": "2026-12-27"}},
            )
