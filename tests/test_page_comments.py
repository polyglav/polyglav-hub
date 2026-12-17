from __future__ import annotations

from pathlib import Path

import pytest

import polyglav_blocks
import polyglav_pages
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_from_catalog
from polyglav_hub.domain.comments import create_comment, list_comments
from polyglav_hub.domain.notifications import list_notifications
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.extensions.runtime import load_extensions
from polyglav_hub.extensions.sync import sync_catalog
from polyglav_blocks import services as blocks
from polyglav_pages import services as pages

FIXTURE_PACKAGES = Path(__file__).parent / "fixtures" / "packages"


def _setup(app, client, db, monkeypatch):
    from polyglav_hub.extensions import discovery
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    assert sync_catalog(
        db,
        [
            str(FIXTURE_PACKAGES),
            str(Path(polyglav_blocks.__file__).parent),
            str(Path(polyglav_pages.__file__).parent),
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
        member = create_user(db, "member@example.com", "Member", "a long password")
        app_row = install_from_catalog(db, owner["id"], "sample-app")
        db.execute(
            "INSERT INTO memberships (app_id, user_id, role, created_at, updated_at) VALUES (?, ?, 'member', 'now', 'now')",
            (app_row["id"], member["id"]),
        )
    return app_row, owner, member, csrf


def test_page_and_block_comment_targets_with_anchors_and_notifications(
    app, client, db, monkeypatch
) -> None:
    app_row, owner, member, csrf = _setup(app, client, db, monkeypatch)
    with app.app_context(), transaction(db):
        page = pages.create_page(db, app_row["id"], owner["id"], "Spec")
        block = blocks.create_block(
            db, app_row["id"], "pages.page", page["id"], owner["id"], "paragraph", "Body"
        )
        comment = create_comment(
            db,
            app_row["id"],
            owner["id"],
            "pages.page",
            page["id"],
            "Mention @member@example.com",
            anchor={"block_id": block["id"]},
        )
        assert comment["anchor"] == {"block_id": block["id"]}
        block_comment = create_comment(
            db,
            app_row["id"],
            member["id"],
            "pages.block",
            block["id"],
            "Block note",
        )
        assert block_comment["target_type"] == "pages.block"
        assert len(list_comments(db, app_row["id"], "pages.page", page["id"], actor_id=owner["id"])) == 1
        assert list_notifications(db, member["id"])[0]["type"] == "comment.mention"
        with pytest.raises(ApiError) as bad_anchor:
            create_comment(
                db, app_row["id"], owner["id"], "pages.page", page["id"], "Bad", anchor={"x": 1}
            )
        assert bad_anchor.value.status == 422
        with pytest.raises(ApiError) as missing:
            create_comment(db, app_row["id"], owner["id"], "pages.page", "missing", "Bad")
        assert missing.value.status == 404
    api = client.get(
        f"/api/v1/apps/{app_row['id']}/comments?target_type=pages.block&target_id={block['id']}"
    )
    assert api.status_code == 200
    assert len(api.get_json()["data"]["comments"]) == 1
    created = client.post(
        f"/api/v1/apps/{app_row['id']}/comments",
        json={"target_type": "pages.page", "target_id": page["id"], "body": "API note"},
        headers={"X-CSRF-Token": csrf},
    )
    assert created.status_code == 201
