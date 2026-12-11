from __future__ import annotations

import pytest

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import (
    get_app_by_definition,
    get_membership,
    install_app,
    join_open_app,
    list_apps_for_user,
    list_open_apps,
    update_app,
)
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError


def definition(key: str, name: str, slug: str, **extra):
    return {"key": key, "name": name, "slug": slug, **extra}


def test_install_app_assigns_owner_membership(db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        app = install_app(
            db,
            owner["id"],
            definition("pages", "Pages", "pages", description="Shared pages"),
        )
    assert app["definition_key"] == "pages"
    assert app["install_origin"] == "catalog"
    assert app["name"] == "Pages"
    assert app["slug"] == "pages"
    assert app["role"] == "owner"
    assert get_membership(db, app["id"], owner["id"])["role"] == "owner"
    assert [item["id"] for item in list_apps_for_user(db, owner["id"])] == [app["id"]]
    assert get_app_by_definition(db, "pages")["id"] == app["id"]


def test_single_definition_instance_and_validation(db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        install_app(db, owner["id"], definition("pages", "Pages", "pages"))
    with pytest.raises(ApiError) as error:
        install_app(db, owner["id"], definition("pages", "Other Pages", "other-pages"))
    assert error.value.status == 409
    with pytest.raises(ApiError) as error:
        install_app(db, owner["id"], definition("databases", "Pages Two", "pages"))
    assert error.value.status == 409
    for bad in (
        {"key": "", "name": "Pages", "slug": "pages"},
        {"key": "databases", "name": "", "slug": "databases"},
        {"key": "databases", "name": "Databases", "slug": "bad slug"},
        {"key": "databases", "name": "Databases", "slug": "databases", "join_policy": "closed"},
        {
            "key": "databases",
            "name": "Databases",
            "slug": "databases",
            "description": "x" * 1001,
        },
    ):
        with pytest.raises(ApiError) as error:
            install_app(db, owner["id"], bad)
        assert error.value.status == 422


def test_open_installed_app_join(db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        member = create_user(db, "member@example.com", "Member", "a long password")
        open_app = install_app(
            db,
            owner["id"],
            definition("pages", "Pages", "pages", join_policy="open"),
        )
        closed_app = install_app(db, owner["id"], definition("databases", "Databases", "databases"))
    assert [item["id"] for item in list_open_apps(db, member["id"])] == [open_app["id"]]
    with transaction(db):
        joined = join_open_app(db, open_app["id"], member["id"])
    assert joined["role"] == "member"
    assert list_open_apps(db, member["id"]) == []
    with pytest.raises(ApiError) as error:
        join_open_app(db, open_app["id"], member["id"])
    assert error.value.status == 409
    with pytest.raises(ApiError) as error:
        join_open_app(db, closed_app["id"], member["id"])
    assert error.value.status == 403


def test_update_only_allows_declared_description_and_join_policy(db) -> None:
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password")
        app = install_app(
            db,
            owner["id"],
            definition("pages", "Pages", "pages", description="Old"),
        )
        updated = update_app(
            db,
            app["id"],
            description="New",
            join_policy="open",
        )
    assert updated["name"] == "Pages"
    assert updated["slug"] == "pages"
    assert updated["description"] == "New"
    assert updated["join_policy"] == "open"
    with pytest.raises(TypeError):
        update_app(db, app["id"], name="Renamed")  # type: ignore[call-arg]
    with pytest.raises(ApiError) as error:
        update_app(db, app["id"], join_policy="bad")
    assert error.value.status == 422
