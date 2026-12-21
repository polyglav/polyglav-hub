from __future__ import annotations

import pytest
from flask import Flask

from polyglav_hub.db import transaction
from polyglav_hub.domain.hub_permissions import (
    HUB_PERMISSIONS,
    create_hub_role,
    delete_hub_role,
    effective_hub_permissions,
    hub_can,
    list_hub_roles,
    list_user_hub_roles,
    set_user_role_keys,
)
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError


def test_hub_permission_catalog_and_builtin_roles(db) -> None:
    roles = list_hub_roles(db)
    assert {role["key"] for role in roles} >= {"administrator", "member"}
    admin = next(role for role in roles if role["key"] == "administrator")
    member = next(role for role in roles if role["key"] == "member")
    assert set(admin["permissions"]) == set(HUB_PERMISSIONS)
    assert member["permissions"] == []
    assert admin["is_system"] and member["is_system"]


def test_user_roles_assign_and_protect_last_manager(app: Flask, db) -> None:
    with transaction(db):
        admin = create_user(db, "admin@example.com", "Admin", "a long password", is_admin=True)
        user = create_user(db, "user@example.com", "User", "a long password")
    assert hub_can(db, admin["id"], "hub.apps.install")
    assert not hub_can(db, user["id"], "hub.apps.install")
    assert [role["key"] for role in list_user_hub_roles(db, user["id"])] == ["member"]

    with transaction(db):
        role = create_hub_role(
            db,
            admin["id"],
            key="installer",
            name="Installer",
            permissions=["hub.apps.install", "hub.roles.read"],
        )
        set_user_role_keys(db, admin["id"], user["id"], ["member", "installer"])
    assert hub_can(db, user["id"], "hub.apps.install")
    assert "hub.apps.install" in effective_hub_permissions(db, user["id"])

    with pytest.raises(ApiError) as error:
        with transaction(db):
            set_user_role_keys(db, admin["id"], admin["id"], ["member"])
    assert error.value.status == 409

    with pytest.raises(ApiError) as error:
        with transaction(db):
            delete_hub_role(db, role["id"])
    assert error.value.status == 409
