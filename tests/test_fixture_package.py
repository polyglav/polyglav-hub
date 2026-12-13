from __future__ import annotations

from pathlib import Path

from flask import Flask

from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.catalog import (
    dependency_map,
    get_app_definition,
    get_module,
    list_packages,
)
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def test_fixture_packages_discover_sync_migrate_register_and_install(
    app: Flask, db, monkeypatch
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    result = sync_catalog(db, [str(FIXTURE_PACKAGES)], kernel_version="0.3.0")
    assert result["errors"] == []
    assert sorted(result["packages"]) == ["sample-app-pkg", "sample-module"]
    assert result["migrations"] == {
        "sample-app-pkg": ["0001_sample_app"],
        "sample-module": ["0001_sample"],
    }
    assert [item["key"] for item in list_packages(db)] == ["sample-app-pkg", "sample-module"]
    assert get_module(db, "sample")["version"] == "1.0.0"
    definition = get_app_definition(db, "sample-app")
    assert definition is not None
    assert definition["package_key"] == "sample-app-pkg"
    assert definition["depends_on"] == {"sample": ">=1.0.0,<2.0.0"}
    assert definition["settings"]["greeting"]["default"] == "Hello"
    assert dependency_map(db, "app_definition", "sample-app") == {
        "sample": ">=1.0.0,<2.0.0"
    }
    assert db.execute(
        "SELECT name FROM sqlite_master WHERE name = 'sample_module_notes'"
    ).fetchone()
    assert db.execute(
        "SELECT name FROM sqlite_master WHERE name = 'sample_app_items'"
    ).fetchone()
    with app.app_context():
        load_extensions(app)
    registry = app.extensions["extensions"]
    assert registry.errors == []
    assert registry.get_contribution("tools", "sample.tool")["package_key"] == "sample-module"
    assert (
        registry.get_contribution("tools", "sample.app_tool")["package_key"]
        == "sample-app-pkg"
    )
    assert registry.get_contribution("comment_targets", "sample.comment")
    assert registry.components["sample_widget"]["package_key"] == "sample-module"
    with app.app_context():
        assert str(registry.render_component("sample_widget", {"label": "Hi"})) == "<span>Hi</span>"
        assert str(registry.render_slot("app_nav")) == "<span>Sample module slot</span>"
    client = app.test_client()
    assert client.get("/sample-module/ping").get_json() == {"module": "sample", "ok": True}
    assert client.get("/a/sample-app/sample-app/ping").status_code == 404
    assert client.get("/packages/sample-module/static/sample.txt").status_code == 401
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    registered = client.post(
        "/api/v1/auth/register",
        json={
            "email": "owner@example.com",
            "password": "a long password",
            "display_name": "Owner",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert registered.status_code == 201
    assert client.get("/packages/sample-module/static/sample.txt").status_code == 200
    catalog = client.get("/api/v1/app-definitions").get_json()["data"]["app_definitions"]
    assert [item["key"] for item in catalog] == ["sample-app"]
    installed = client.post(
        "/api/v1/app-definitions/sample-app/install",
        headers={"X-CSRF-Token": csrf},
    )
    assert installed.status_code == 201
    app_data = installed.get_json()["data"]["app"]
    assert app_data["slug"] == "sample-app"
    assert app_data["definition_version"] == "2.0.0"
    assert dependency_map(db, "app", app_data["id"]) == {"sample": ">=1.0.0,<2.0.0"}
    assert client.get("/a/sample-app/sample-app/ping").get_json() == {
        "app": "sample-app",
        "slug": "sample-app",
        "ok": True,
    }
    assert client.get("/a/sample-app/packages/sample-app-pkg/static/app.txt").status_code == 200
    settings = client.get(f"/api/v1/apps/{app_data['id']}/settings").get_json()["data"]
    assert settings["settings"] == {"greeting": "Hello"}
    changed = client.patch(
        f"/api/v1/apps/{app_data['id']}/settings",
        json={"settings": {"greeting": "Welcome"}},
        headers={"X-CSRF-Token": csrf},
    )
    assert changed.status_code == 200
    disabled = client.post(
        f"/api/v1/apps/{app_data['id']}/disable",
        headers={"X-CSRF-Token": csrf},
    )
    assert disabled.status_code == 200
    assert client.get("/a/sample-app/sample-app/ping").status_code == 404
    assert client.get("/a/sample-app/packages/sample-app-pkg/static/app.txt").status_code == 404
    assert client.get("/sample-module/ping").status_code == 200
