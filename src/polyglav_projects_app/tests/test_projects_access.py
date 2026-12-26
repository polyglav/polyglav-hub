from __future__ import annotations

import json
from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_databases
import polyglav_pages
import polyglav_projects_app
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.clock import new_id, now_iso
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_projects_app import services


def _setup(app, client, db, monkeypatch):
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    synced = sync_catalog(
        db,
        [
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
            str(Path(polyglav_databases.__file__).parent),
            str(Path(polyglav_projects_app.__file__).parent),
        ],
        kernel_version="0.14.0",
    )
    assert synced["errors"] == []
    with app.app_context():
        load_extensions(app)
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


def test_task_progress_uses_leaves_blocks_and_cancellation(app, client, db, monkeypatch) -> None:
    app_row, owner, member, _outsider = _setup(app, client, db, monkeypatch)
    app_id = app_row["id"]
    with app.app_context(), transaction(db):
        project = services.create_project(db, app_id, owner["id"], "Progress")
        root = services.create_task(db, app_id, project["id"], owner["id"], "Root")
        child = services.create_task(
            db, app_id, project["id"], owner["id"], "Checklist task", parent_id=root["id"]
        )
        finished = services.create_task(
            db, app_id, project["id"], owner["id"], "Done", parent_id=root["id"]
        )
        canceled = services.create_task(
            db, app_id, project["id"], owner["id"], "Dropped", parent_id=root["id"]
        )
        services.set_task_status(db, app_id, finished["id"], "finished", owner["id"])
        services.set_task_status(db, app_id, canceled["id"], "canceled", owner["id"])
        for checked in (True, False):
            block_id = new_id()
            now = now_iso()
            db.execute(
                """
                INSERT INTO blocks
                    (id, app_id, container_type, container_id, type, text, properties_json,
                     position, created_by, created_at, updated_at)
                VALUES (?, ?, 'pages.page', ?, 'task', 'Item', ?, 0, ?, ?, ?)
                """,
                (
                    block_id,
                    app_id,
                    project["id"],
                    json.dumps({"checked": checked}),
                    owner["id"],
                    now,
                    now,
                ),
            )
            db.execute(
                """
                INSERT INTO project_task_blocks
                    (id, app_id, task_id, block_id, link_kind, created_by, created_at)
                VALUES (?, ?, ?, ?, 'checklist', ?, ?)
                """,
                (new_id(), app_id, child["id"], block_id, owner["id"], now),
            )
        progress = services.task_progress_map(db, app_id, project["id"])
        assert progress[child["id"]] == pytest.approx(0.5)
        assert progress[finished["id"]] == pytest.approx(1.0)
        assert progress[canceled["id"]] is None
        assert progress[root["id"]] == pytest.approx(0.75)
        assert services.project_progress(db, app_id, project["id"]) == pytest.approx(0.75)
        assert services.task_progress_map(
            db, app_id, project["id"], use_task_blocks=False
        )[root["id"]] == pytest.approx(0.5)
        assert services.project_progress(
            db, app_id, project["id"], use_task_blocks=False
        ) == pytest.approx(0.5)
        with pytest.raises(ApiError):
            services.set_task_parent(db, app_id, root["id"], child["id"], owner["id"])


def test_task_block_lookup_creation_and_checklist_link(app, client, db, monkeypatch) -> None:
    app_row, owner, _member, _outsider = _setup(app, client, db, monkeypatch)
    app_id = app_row["id"]
    with app.app_context(), transaction(db):
        project = services.create_project(db, app_id, owner["id"], "Block tasks")
        block_id = new_id()
        now = now_iso()
        db.execute(
            """
            INSERT INTO blocks
                (id, app_id, container_type, container_id, type, text, properties_json,
                 position, created_by, created_at, updated_at)
            VALUES (?, ?, 'pages.page', ?, 'task', 'Write release notes', '{}', 0, ?, ?, ?)
            """,
            (block_id, app_id, project["id"], owner["id"], now, now),
        )
    base = f"/api/v1/apps/{app_id}/projects"
    created = client.post(
        base + "/task-blocks",
        json={"project_id": project["id"], "block_id": block_id},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert created.status_code == 201
    task = created.get_json()["data"]["task"]
    assert task["title"] == "Write release notes"
    repeated = client.post(
        base + "/task-blocks",
        json={"project_id": project["id"], "block_id": block_id},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert repeated.get_json()["data"]["task"]["id"] == task["id"]
    lookup = client.get(
        base + f"/tasks/lookup?project_id={project['id']}&q=release"
    )
    assert lookup.status_code == 200
    assert [item["id"] for item in lookup.get_json()["data"]["tasks"]] == [task["id"]]
    finished = client.put(
        base + f"/tasks/{task['id']}/status",
        json={"status": "finished"},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert finished.status_code == 200
    assert finished.get_json()["data"]["task"]["closed_on"]


def test_project_and_task_api_requires_project_access(app, client, db, monkeypatch) -> None:
    app_row, owner, member, _outsider = _setup(app, client, db, monkeypatch)
    app_id = app_row["id"]
    base = f"/api/v1/apps/{app_id}/projects"
    csrf = _csrf(client)
    created = client.post(
        base + "/projects",
        json={"title": "API project", "description": "Visible to owner"},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
    project = created.get_json()["data"]["project"]
    milestone = client.post(
        base + f"/projects/{project['id']}/milestones",
        json={"title": "Beta", "due_on": "2027-01-15"},
        headers={"X-CSRF-Token": csrf},
    )
    assert milestone.status_code == 201
    task = client.post(
        base + f"/projects/{project['id']}/tasks",
        json={"title": "Ship API", "milestone_id": milestone.get_json()["data"]["milestone"]["id"]},
        headers={"X-CSRF-Token": csrf},
    )
    assert task.status_code == 201
    detail = client.get(base + f"/projects/{project['id']}")
    assert detail.status_code == 200
    assert len(detail.get_json()["data"]["tasks"]) == 1
    with app.app_context(), transaction(db):
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_id, member["id"]),
        )
    member_client = app.test_client()
    member_csrf = member_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    member_client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert member_client.get(base + "/projects").get_json()["data"]["projects"] == []
    assert member_client.get(base + f"/projects/{project['id']}").status_code == 404


def test_projects_landing_and_project_page_render(app, client, db, monkeypatch) -> None:
    app_row, owner, _member, _outsider = _setup(app, client, db, monkeypatch)
    with app.app_context(), transaction(db):
        project = services.create_project(db, app_row["id"], owner["id"], "Visible project")
    landing = client.get("/a/projects")
    assert landing.status_code == 200
    assert "Visible project" in landing.get_data(as_text=True)
    detail = client.get(f"/a/projects/projects/{project['id']}")
    assert detail.status_code == 200
    html = detail.get_data(as_text=True)
    assert "Visible project" in html
    assert "Add task" in html
    with app.app_context(), transaction(db):
        task = services.create_task(db, app_row["id"], project["id"], owner["id"], "Rendered task")
    detail = client.get(f"/a/projects/projects/{project['id']}")
    html = detail.get_data(as_text=True)
    assert task["title"] in html
    assert "0%" in html
    assert 'data-task-lookup="1"' in html
    script = (
        Path(polyglav_projects_app.__file__).parent / "static" / "projects-app.js"
    ).read_text()
    assert "blocks:created" in script
    assert "projects/task-blocks" in script
    assert "projects/tasks/lookup" in script


def test_protocol_page_links_tasks_and_previous_protocol(app, client, db, monkeypatch) -> None:
    app_row, owner, _member, _outsider = _setup(app, client, db, monkeypatch)
    app_id = app_row["id"]
    with app.app_context(), transaction(db):
        project = services.create_project(db, app_id, owner["id"], "Protocols")
        first = services.create_protocol(
            db,
            app_id,
            project["id"],
            owner["id"],
            "Kickoff",
            "2026-12-24T10:00",
            "2026-12-24T11:00",
            "Europe/Berlin",
        )
        second = services.create_protocol(
            db,
            app_id,
            project["id"],
            owner["id"],
            "Review",
            "2026-12-25T10:00",
            "2026-12-25T11:00",
            "Europe/Berlin",
        )
        assert services.require_protocol(
            db, app_id, first["id"], project["id"], owner["id"]
        )["next_protocol_id"] == second["id"]
        assert services.require_protocol(
            db, app_id, second["id"], project["id"], owner["id"]
        )["previous_protocol_id"] == first["id"]
        block_id = new_id()
        now = now_iso()
        db.execute(
            """
            INSERT INTO blocks
                (id, app_id, container_type, container_id, type, text, properties_json,
                 position, created_by, created_at, updated_at)
            VALUES (?, ?, 'pages.page', ?, 'task', 'Follow up', '{}', 0, ?, ?, ?)
            """,
            (block_id, app_id, second["page_id"], owner["id"], now, now),
        )
    base = f"/api/v1/apps/{app_id}/projects"
    linked = client.post(
        base + "/task-blocks",
        json={"project_id": project["id"], "block_id": block_id, "protocol_id": second["id"]},
        headers={"X-CSRF-Token": _csrf(client)},
    )
    assert linked.status_code == 201
    with app.app_context():
        relation = db.execute(
            "SELECT task_id FROM project_task_protocols WHERE protocol_id = ?",
            (second["id"],),
        ).fetchone()
        assert relation["task_id"] == linked.get_json()["data"]["task"]["id"]
    page = client.get(
        f"/a/projects/projects/{project['id']}/protocols/{second['id']}"
    )
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Review" in html
    assert "Previous protocol" in html
    assert "data-block-editor" in html


def test_project_documents_and_notes_reuse_pages_and_blocks(app, client, db, monkeypatch) -> None:
    app_row, owner, _member, _outsider = _setup(app, client, db, monkeypatch)
    app_id = app_row["id"]
    with app.app_context(), transaction(db):
        project = services.create_project(db, app_id, owner["id"], "Content")
        document = services.create_project_page(
            db, app_id, owner["id"], "Specification", project_id=project["id"], kind="document"
        )
        note = services.create_project_page(db, app_id, owner["id"], "Loose note", kind="note")
    document_page = client.get(
        f"/a/projects/projects/{project['id']}/documents/{document['page_id']}"
    )
    assert document_page.status_code == 200
    assert "data-block-editor" in document_page.get_data(as_text=True)
    note_page = client.get(f"/a/projects/notes/{note['page_id']}")
    assert note_page.status_code == 200
    assert "Loose note" in note_page.get_data(as_text=True)
    landing = client.get("/a/projects")
    assert "Loose note" in landing.get_data(as_text=True)


def test_project_access_screen_grants_and_revokes_members(app, client, db, monkeypatch) -> None:
    app_row, owner, member, _outsider = _setup(app, client, db, monkeypatch)
    app_id = app_row["id"]
    with app.app_context(), transaction(db):
        project = services.create_project(db, app_id, owner["id"], "Shared project")
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_id, member["id"]),
        )
    detail = client.get(f"/a/projects/projects/{project['id']}")
    assert "Project access" in detail.get_data(as_text=True)
    granted = client.post(
        f"/a/projects/projects/{project['id']}/access",
        data={"_csrf": _csrf(client), "user_id": member["id"], "role": "viewer"},
    )
    assert granted.status_code == 302
    with app.app_context():
        assert services.effective_role(db, app_id, project["id"], member["id"]) == "viewer"
    member_client = app.test_client()
    member_csrf = member_client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    member_client.post(
        "/api/v1/auth/login",
        json={"email": "member@example.com", "password": "a long password"},
        headers={"X-CSRF-Token": member_csrf},
    )
    assert member_client.get(f"/a/projects/projects/{project['id']}").status_code == 200


def test_project_custom_fields_use_a_managed_database_schema(app, client, db, monkeypatch) -> None:
    app_row, owner, _member, _outsider = _setup(app, client, db, monkeypatch)
    app_id = app_row["id"]
    with app.app_context(), transaction(db):
        project = services.create_project(db, app_id, owner["id"], "Customized")
        field = services.add_custom_field(db, app_id, owner["id"], "project", "Risk", "select", options=["Low", "High"])
        record = services.set_custom_field_value(
            db, app_id, owner["id"], "project", project["id"], {field["key"]: "High"}
        )
        assert record["values"][field["key"]] == "High"
        schema = db.execute(
            "SELECT database_id FROM project_custom_schemas WHERE app_id = ? AND entity_type = 'project'",
            (app_id,),
        ).fetchone()
        database = db.execute("SELECT schema_locked FROM databases WHERE id = ?", (schema["database_id"],)).fetchone()
        assert database["schema_locked"] == 1


def test_directory_keeps_external_people_separate_from_users(app, client, db, monkeypatch) -> None:
    app_row, _owner, _member, _outsider = _setup(app, client, db, monkeypatch)
    app_id = app_row["id"]
    base = f"/api/v1/apps/{app_id}/projects"
    csrf = _csrf(client)
    location = client.post(
        base + "/locations",
        json={"name": "Video call", "kind": "online", "url": "https://meet.example.com/room"},
        headers={"X-CSRF-Token": csrf},
    )
    assert location.status_code == 201
    company = client.post(
        base + "/companies",
        json={
            "name": "External firm",
            "kind": "company",
            "location_id": location.get_json()["data"]["location"]["id"],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert company.status_code == 201
    person = client.post(
        base + "/people",
        json={
            "name": "External guest",
            "kind": "external",
            "company_id": company.get_json()["data"]["company"]["id"],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert person.status_code == 201
    assert person.get_json()["data"]["person"]["user_id"] is None
    directory = client.get(base + "/directory")
    assert directory.status_code == 200
    assert directory.get_json()["data"]["people"][0]["name"] == "External guest"


def _csrf(client) -> str:
    return str(client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"])
