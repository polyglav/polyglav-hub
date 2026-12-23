from __future__ import annotations

from pathlib import Path

import polyglav_blocks
import polyglav_pages
import polyglav_projects_app
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.domain.users import create_user
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_projects_app import services


def _setup(app, client, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    synced = sync_catalog(
        db,
        [
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
            str(Path(polyglav_projects_app.__file__).parent),
        ],
        kernel_version="0.14.0",
    )
    assert synced["errors"] == []
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    owner = client.post(
        "/api/v1/auth/register",
        json={"email": "owner@example.com", "password": "a long password", "display_name": "Owner"},
        headers={"X-CSRF-Token": csrf},
    ).get_json()["data"]["user"]
    with transaction(db):
        member = create_user(db, "member@example.com", "Member", "a long password")
        outsider = create_user(db, "outsider@example.com", "Outsider", "a long password")
        app_row = install_from_catalog(db, owner["id"], "projects")
    return app_row, owner, member, outsider


def test_project_access_grants_and_teams(app, client, db, monkeypatch) -> None:
    app_row, owner, member, outsider = _setup(app, client, db, monkeypatch)
    app_id = app_row["id"]
    with app.app_context(), transaction(db):
        project = services.create_project(db, app_id, owner["id"], "Private launch")
        assert services.effective_role(db, app_id, project["id"], owner["id"]) == "owner"
        assert services.effective_role(db, app_id, project["id"], member["id"]) is None
        assert not services.can_access_project(db, app_id, project["id"], outsider["id"])

        services.grant_access(
            db, app_id, project["id"], owner["id"], "user", member["id"], "editor"
        )
        assert services.can_access_project(db, app_id, project["id"], member["id"], minimum="editor")
        assert not services.can_access_project(
            db, app_id, project["id"], member["id"], minimum="manager"
        )

        team_id = new_id()
        now = now_iso()
        db.execute(
            """
            INSERT INTO project_teams
                (id, app_id, name, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (team_id, app_id, "Reviewers", owner["id"], now, now),
        )
        db.execute(
            """
            INSERT INTO project_team_members (id, app_id, team_id, user_id, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (new_id(), app_id, team_id, outsider["id"], now),
        )
        services.grant_access(
            db, app_id, project["id"], owner["id"], "team", team_id, "viewer"
        )
        assert services.can_access_project(db, app_id, project["id"], outsider["id"])

        services.revoke_access(db, app_id, project["id"], owner["id"], "user", member["id"])
        assert services.effective_role(db, app_id, project["id"], member["id"]) is None
        assert services.effective_role(db, app_id, project["id"], outsider["id"], "admin") == "owner"
