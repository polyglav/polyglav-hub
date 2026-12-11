from __future__ import annotations

from polyglav_hub.db import transaction
from polyglav_hub.domain.audit import list_audit, write_audit
from polyglav_hub.domain.users import create_user


def test_write_and_list_audit(db) -> None:
    with transaction(db):
        user = create_user(db, "owner@example.com", "Owner", "a long password")
        first = write_audit(
            db,
            user["id"],
            "app.created",
            "app",
            "app-1",
            app_id="app-1",
            details={"name": "Team"},
            ip_address="127.0.0.1",
            user_agent="pytest",
            created_at="2026-01-01T00:00:01+00:00",
        )
        second = write_audit(
            db,
            user["id"],
            "auth.login",
            "user",
            user["id"],
            created_at="2026-01-01T00:00:02+00:00",
        )
    assert first["details"] == {"name": "Team"}
    assert first["ip_address"] == "127.0.0.1"
    assert second["details"] == {}
    records = list_audit(db)
    assert [record["id"] for record in records] == [second["id"], first["id"]]
    app_records = list_audit(db, app_id="app-1")
    assert [record["id"] for record in app_records] == [first["id"]]
    action_records = list_audit(db, action="auth.login")
    assert [record["id"] for record in action_records] == [second["id"]]


def test_list_audit_filters_and_limits(db) -> None:
    with transaction(db):
        for index in range(3):
            write_audit(
                db,
                None,
                "test.event",
                "thing",
                str(index),
                created_at=f"2026-01-01T00:00:0{index}+00:00",
            )
    records = list_audit(db, entity_type="thing", limit=2)
    assert len(records) == 2
    assert records[0]["entity_id"] == "2"
    assert list_audit(db, entity_id="0")[0]["entity_id"] == "0"
