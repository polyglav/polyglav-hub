from __future__ import annotations

import pytest
from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.revisions import (
    list_revisions,
    record_revision,
    restore_revision,
)
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.context import ExtensionContext


def _setup(app: Flask, client: FlaskClient, csrf: str, db):
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    )
    owner = reg.get_json()["data"]["user"]
    with transaction(db):
        outsider = create_user(db, "out@example.com", "Out", "a long password")
        app_row = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages"})
    registry = app.extensions["extensions"]
    registry.set_active_checker(None)
    restored = []
    ExtensionContext(registry, "test-package").add_revision_handler(
        {
            "key": "sample.doc",
            "exists": lambda connection, app_id, target_id: target_id == "doc-1",
            "can_access": lambda connection, app_id, target_id, user_id: user_id != outsider["id"],
            "restore": lambda connection, revision: restored.append(revision["data"]) or revision["data"],
        }
    )
    return owner, outsider, app_row, registry, restored


def test_revision_record_list_restore_active_handlers(app: Flask, client: FlaskClient, csrf: str, db) -> None:
    owner, outsider, app_row, registry, restored = _setup(app, client, csrf, db)
    with app.app_context(), transaction(db):
        first = record_revision(db, app_row["id"], "sample.doc", "doc-1", {"title": "One"}, owner["id"], "initial", kind="minor")
        second = record_revision(db, app_row["id"], "sample.doc", "doc-1", {"title": "Two"}, owner["id"], kind="major", label="Release")
        assert (first["revision_number"], second["revision_number"]) == (1, 2)
        assert second["kind"] == "major" and second["label"] == "Release"
        assert first["kind"] == "minor"
        listed = list_revisions(db, app_row["id"], "sample.doc", "doc-1", limit=1)
        assert [item["revision_number"] for item in listed] == [2]
        result = restore_revision(db, app_row["id"], first["id"], actor_id=owner["id"])
        assert result["result"] == {"title": "One"}
        assert restored == [{"title": "One"}]
        with pytest.raises(ApiError) as error:
            record_revision(db, app_row["id"], "missing", "doc-1", {})
        assert error.value.status == 422
        with pytest.raises(ApiError) as error:
            record_revision(db, app_row["id"], "sample.doc", "missing", {})
        assert error.value.status == 404
        with pytest.raises(ApiError) as error:
            record_revision(db, app_row["id"], "sample.doc", "doc-1", {}, outsider["id"])
        assert error.value.status == 403
        with pytest.raises(ApiError) as error:
            record_revision(db, app_row["id"], "sample.doc", "doc-1", {"bad": object()})
        assert error.value.status == 422
    registry.set_active_checker(lambda key: False)
    with app.app_context(), transaction(db):
        with pytest.raises(ApiError) as error:
            record_revision(db, app_row["id"], "sample.doc", "doc-1", {})
        assert error.value.status == 422
    registry.set_active_checker(None)
    response = client.post(
        f"/api/v1/apps/{app_row['id']}/revisions",
        json={"target_type": "sample.doc", "target_id": "doc-1", "data": {"v": 1}, "reason": "api"},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    revision = response.get_json()["data"]["revision"]
    assert revision["revision_number"] == 3
    assert client.get(f"/api/v1/apps/{app_row['id']}/revisions?target_type=sample.doc&target_id=doc-1&limit=2").status_code == 200
    shown = client.get(f"/api/v1/apps/{app_row['id']}/revisions/{revision['id']}")
    assert shown.status_code == 200
    restored_api = client.post(
        f"/api/v1/apps/{app_row['id']}/revisions/{revision['id']}/restore",
        headers={"X-CSRF-Token": csrf},
    )
    assert restored_api.status_code == 200
    assert restored_api.get_json()["data"]["restored"] is True
    assert client.get(f"/api/v1/apps/{app_row['id']}/revisions/missing").status_code == 404
    assert client.get(f"/api/v1/apps/{app_row['id']}/revisions").status_code == 422
