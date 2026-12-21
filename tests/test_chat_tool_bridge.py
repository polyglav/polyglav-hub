from __future__ import annotations

import pytest
from flask import Flask

from polyglav_chat import tool_bridge
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.catalog import (
    upsert_app_definition,
    upsert_module,
    upsert_package,
)
from polyglav_hub.extensions.manifest import validate_package_manifest


def _seed(db, tmp_path):
    root = tmp_path / "packages"
    consumer = {
        "key": "pages",
        "name": "Pages",
        "version": "1.0.0",
        "api_version": 1,
        "kernel_version": ">=0.6.0,<1.0",
        "entry": "entry.py:register",
        "modules": [{"key": "pages", "name": "Pages", "version": "1.0.0"}],
    }
    package = validate_package_manifest(consumer, source="local")
    app_def = {
        "key": "pages",
        "package_key": "pages",
        "name": "Pages",
        "slug": "pages",
        "version": "1.0.0",
        "description": "Pages",
        "icon": "note",
        "join_policy": "invite_only",
        "depends_on": {"pages": ">=1.0.0"},
        "permissions": [],
        "settings": {},
        "nav": [],
    }
    with transaction(db):
        upsert_package(db, package, str(root / "pages" / "manifest.json"))
        upsert_module(db, package["modules"][0])
        upsert_app_definition(db, app_def)
    return root


def test_scope_tool_filtering_and_execution(app: Flask, db, tmp_path) -> None:
    _seed(db, tmp_path)
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password", is_admin=True)
        other = create_user(db, "other@example.com", "Other", "a long password")
        first = install_app(db, owner["id"], {"key": "pages", "name": "Pages", "slug": "pages", "version": "1.0.0", "depends_on": {"pages": ">=1.0.0"}})
    registry = app.extensions["extensions"]

    def fake_tool(context, arguments):
        return {"app_id": context["app_id"], "user_id": context["user_id"]}

    with transaction(db):
        registry.register_contribution(
            "tools",
            "pages.test",
            {
                "key": "pages.test",
                "name": "Test tool",
                "description": "Test",
                "parameters": {},
                "handler": fake_tool,
            },
            "pages",
        )
    with app.app_context():
        assert tool_bridge.list_tools(db, owner["id"], "web") == []
        with pytest.raises(ApiError) as error:
            tool_bridge.execute_tool(db, owner["id"], "web", "pages.test")
        assert error.value.status == 403
        app_tools = tool_bridge.list_tools(db, owner["id"], "app", first["id"])
        assert [tool["key"] for tool in app_tools] == ["pages.test"]
        with pytest.raises(ApiError):
            tool_bridge.list_tools(db, other["id"], "app", first["id"])
        result = tool_bridge.execute_tool(
            db, owner["id"], "app", "pages.test", context_app_id=first["id"]
        )
        assert result == {"app_id": first["id"], "user_id": owner["id"]}
        global_result = tool_bridge.execute_tool(
            db,
            owner["id"],
            "all",
            "pages.test",
            {"app_id": first["id"]},
        )
        assert global_result == {"app_id": first["id"], "user_id": owner["id"]}
        with pytest.raises(ApiError):
            tool_bridge.execute_tool(
                db,
                other["id"],
                "all",
                "pages.test",
                {"app_id": first["id"]},
            )
