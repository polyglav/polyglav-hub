from __future__ import annotations

import io
import json
from pathlib import Path

import polyglav_blocks
import polyglav_databases
import polyglav_pages
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"
CONSUMER = Path(__file__).parent / "fixtures" / "database-consumer"


def _setup(app, client, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(
        db,
        [
            str(FIXTURE_PACKAGES),
            str(CONSUMER),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
            str(Path(polyglav_databases.__file__).parent),
        ],
        kernel_version="0.8.0",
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
        plain = install_from_catalog(db, owner["id"], "sample-app")
        member = create_user(db, "member@example.com", "Member", "a long password")
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_row["id"], member["id"]),
        )
    return owner, member, app_row, plain, csrf


def test_databases_api_crud_query_csv_permissions_and_isolation(app, client, db, monkeypatch) -> None:
    owner, member, app_row, plain, csrf = _setup(app, client, db, monkeypatch)
    base = f"/api/v1/apps/{app_row['id']}/databases"
    assert client.get(f"/api/v1/apps/{plain['id']}/databases").status_code == 404
    assert client.get(base).status_code == 200
    assert client.post(base, json={"title": "No CSRF"}).status_code == 403
    created = client.post(base, json={"title": "Recipes", "description": "Food"}, headers={"X-CSRF-Token": csrf})
    assert created.status_code == 201
    database_id = created.get_json()["data"]["database"]["id"]
    detail = client.get(f"{base}/{database_id}")
    assert detail.status_code == 200
    assert len(detail.get_json()["data"]["views"]) == 1
    status = client.post(
        f"{base}/{database_id}/attributes",
        json={"name": "Status", "type": "select", "key": "status", "config": {"options": ["Draft", "Published"]}},
        headers={"X-CSRF-Token": csrf},
    )
    assert status.status_code == 201
    score = client.post(
        f"{base}/{database_id}/attributes",
        json={"name": "Score", "type": "number", "key": "score"},
        headers={"X-CSRF-Token": csrf},
    )
    assert score.status_code == 201
    view = client.post(
        f"{base}/{database_id}/views",
        json={
            "name": "Published",
            "type": "table",
            "config": {
                "fields": ["status", "score"],
                "filters": [{"field": "status", "operator": "is", "value": "Published"}],
                "sorts": [{"field": "score", "direction": "desc"}],
            },
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert view.status_code == 201
    view_id = view.get_json()["data"]["view"]["id"]
    record = client.post(
        f"{base}/{database_id}/records",
        json={"title": "Bread", "values": {"status": "Published", "score": 5}},
        headers={"X-CSRF-Token": csrf},
    )
    assert record.status_code == 201
    record_id = record.get_json()["data"]["record"]["id"]
    client.post(
        f"{base}/{database_id}/records",
        json={"title": "Draft", "values": {"status": "Draft", "score": 9}},
        headers={"X-CSRF-Token": csrf},
    )
    queried = client.get(
        f"{base}/{database_id}/records",
        query_string={"view_id": view_id},
    )
    assert queried.status_code == 200
    result = queried.get_json()["data"]
    assert [item["title"] for item in result["records"]] == ["Bread"]
    assert result["total"] == 1 and result["view"]["name"] == "Published"
    # Inaccessible/invalid module app errors are clear.
    assert client.get(base).status_code == 200
    # Member can read/write content.
    member_client = app.test_client()
    member_csrf = member_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    login = member_client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert login.status_code == 200
    assert member_client.get(base).status_code == 200
    assert member_client.patch(
        f"/api/v1/apps/{app_row['id']}/records/{record_id}",
        json={"values": {"score": 6}},
        headers={"X-CSRF-Token": member_csrf},
    ).status_code == 200
    # Outsider cannot see the app.
    outsider = app.test_client()
    outsider_csrf = outsider.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    outsider.post(
        "/api/v1/auth/register",
        json={"email": "out@example.com", "password": "a long password", "display_name": "Out"},
        headers={"X-CSRF-Token": outsider_csrf},
    )
    assert outsider.get(base).status_code == 403
    csv_response = client.get(f"{base}/{database_id}/export.csv?view_id={view_id}")
    assert csv_response.status_code == 200
    assert csv_response.mimetype == "text/csv"
    assert "attachment; filename=" in csv_response.headers["Content-Disposition"]
    assert b"Title,Status,Score\r\nBread,Published,6\r\n" == csv_response.data
    deletes = client.delete(f"/api/v1/apps/{app_row['id']}/records/{record_id}", headers={"X-CSRF-Token": csrf})
    assert deletes.status_code == 200
    assert "trash_entry" in deletes.get_json()["data"]
    deleted_db = client.delete(f"{base}/{database_id}", headers={"X-CSRF-Token": csrf})
    assert deleted_db.status_code == 200
    assert db.execute("SELECT deleted_at FROM databases WHERE app_id = ? AND id = ?", (app_row["id"], database_id)).fetchone()[0] is not None
    assert owner["id"] != member["id"]
