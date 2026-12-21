from __future__ import annotations

from flask import Flask
from flask.testing import FlaskClient

from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app


def _client(app: Flask) -> tuple[FlaskClient, str]:
    client = app.test_client()
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    return client, csrf


def _register(client: FlaskClient, csrf: str, email: str) -> dict:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "a long password",
            "display_name": email.split("@")[0].title(),
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["user"]


def _install(db, owner_id: str, key: str, name: str, join_policy: str = "invite_only") -> dict:
    with transaction(db):
        return install_app(
            db,
            owner_id,
            {
                "key": key,
                "name": name,
                "slug": key,
                "join_policy": join_policy,
            },
        )


def _token(client: FlaskClient, csrf: str, name: str = "Automation") -> str:
    response = client.post(
        "/api/v1/tokens",
        json={"name": name},
        headers={"X-CSRF-Token": csrf},
    )
    assert response.status_code == 201
    return response.get_json()["data"]["token"]


def test_session_and_token_isolated_between_apps(app: Flask, db) -> None:
    app.config["REGISTER_RATE_LIMIT"] = 100
    owner1, csrf1 = _client(app)
    user1 = _register(owner1, csrf1, "owner1@example.com")
    app1 = _install(db, user1["id"], "pages", "Pages")
    owner2, csrf2 = _client(app)
    user2 = _register(owner2, csrf2, "owner2@example.com")
    app2 = _install(db, user2["id"], "databases", "Databases")
    assert owner1.get(f"/api/v1/apps/{app2['id']}").status_code == 403
    assert owner1.patch(
        f"/api/v1/apps/{app2['id']}",
        json={"description": "Hijack"},
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 403
    assert owner1.get(f"/api/v1/apps/{app2['id']}/members").status_code == 403
    assert owner2.get(f"/api/v1/apps/{app1['id']}").status_code == 403
    token1 = _token(owner1, csrf1)
    automation = app.test_client()
    assert automation.get(
        f"/api/v1/apps/{app2['id']}",
        headers={"Authorization": f"Bearer {token1}"},
    ).status_code == 403
    assert automation.get(
        f"/api/v1/apps/{app1['id']}",
        headers={"Authorization": f"Bearer {token1}"},
    ).status_code == 200
    token2_record = owner2.post(
        "/api/v1/tokens",
        json={"name": "Other"},
        headers={"X-CSRF-Token": csrf2},
    ).get_json()["data"]["api_token"]
    assert owner1.delete(
        f"/api/v1/tokens/{token2_record['id']}",
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 404
    assert "token2" not in str(owner1.get("/api/v1/tokens").get_json()["data"]["tokens"])


def test_invitation_and_membership_isolated(app: Flask, db) -> None:
    app.config["REGISTER_RATE_LIMIT"] = 100
    owner1, csrf1 = _client(app)
    user1 = _register(owner1, csrf1, "owner1@example.com")
    app1 = _install(db, user1["id"], "pages", "Pages")
    owner2, csrf2 = _client(app)
    _register(owner2, csrf2, "owner2@example.com")
    assert owner2.get(f"/api/v1/apps/{app1['id']}/invitations").status_code == 403
    assert owner2.post(
        f"/api/v1/apps/{app1['id']}/invitations",
        json={"email": "invitee@example.com", "role": "member"},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 403
    created = owner1.post(
        f"/api/v1/apps/{app1['id']}/invitations",
        json={"email": "owner2@example.com", "role": "member"},
        headers={"X-CSRF-Token": csrf1},
    ).get_json()["data"]
    token = created["invite_url"].rsplit("/", 1)[-1]
    wrong_email = owner1.post(
        f"/api/v1/invitations/{token}/accept",
        headers={"X-CSRF-Token": csrf1},
    )
    assert wrong_email.status_code == 403
    accepted = owner2.post(
        f"/api/v1/invitations/{token}/accept",
        headers={"X-CSRF-Token": csrf2},
    )
    assert accepted.status_code == 200
    assert accepted.get_json()["data"]["membership"]["role"] == "member"
    owner1_id = owner1.get("/api/v1/me").get_json()["data"]["user"]["id"]
    assert owner2.patch(
        f"/api/v1/apps/{app1['id']}/members/{owner1_id}",
        json={"role": "admin"},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 403
    assert owner2.delete(
        f"/api/v1/apps/{app1['id']}/members/{owner1_id}",
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 403
    assert owner2.post(
        f"/api/v1/apps/{app1['id']}/invitations",
        json={"email": "third@example.com", "role": "member"},
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 403


def test_instance_controls_isolated_from_non_admin(app: Flask, db) -> None:
    app.config["REGISTER_RATE_LIMIT"] = 100
    admin, admin_csrf = _client(app)
    _register(admin, admin_csrf, "admin@example.com")
    user, user_csrf = _client(app)
    _register(user, user_csrf, "user@example.com")
    assert user.get("/api/v1/instance/settings").status_code == 403
    assert user.patch(
        "/api/v1/instance/settings",
        json={"ALLOW_REGISTRATION": False},
        headers={"X-CSRF-Token": user_csrf},
    ).status_code == 403
    assert user.get("/api/v1/instance/roles").status_code == 403
    assert user.post(
        "/api/v1/instance/roles",
        json={"key": "custom", "name": "Custom", "permissions": []},
        headers={"X-CSRF-Token": user_csrf},
    ).status_code == 403
    assert admin.get("/api/v1/instance/roles").status_code == 200


def test_access_requests_isolated_between_apps(app: Flask, db) -> None:
    app.config["REGISTER_RATE_LIMIT"] = 100
    owner1, csrf1 = _client(app)
    user1 = _register(owner1, csrf1, "owner1@example.com")
    app1 = _install(db, user1["id"], "pages", "Pages")
    owner2, csrf2 = _client(app)
    user2 = _register(owner2, csrf2, "owner2@example.com")
    app2 = _install(db, user2["id"], "databases", "Databases")
    requested = owner2.post(
        f"/api/v1/apps/{app1['id']}/access-requests",
        json={"message": "Access please"},
        headers={"X-CSRF-Token": csrf2},
    )
    assert requested.status_code == 201
    request_id = requested.get_json()["data"]["access_request"]["id"]
    assert owner2.get(f"/api/v1/apps/{app1['id']}/access-requests").status_code == 403
    assert owner2.post(
        f"/api/v1/apps/{app1['id']}/access-requests/{request_id}/approve",
        headers={"X-CSRF-Token": csrf2},
    ).status_code == 403
    assert owner1.post(
        f"/api/v1/apps/{app2['id']}/access-requests/{request_id}/approve",
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 403
    assert owner1.post(
        f"/api/v1/apps/{app1['id']}/access-requests/{request_id}/approve",
        headers={"X-CSRF-Token": csrf1},
    ).status_code == 200
    assert owner2.get(f"/api/v1/apps/{app1['id']}").status_code == 200
