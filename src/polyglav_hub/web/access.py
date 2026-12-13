from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request

from ..auth import client_ip, current_user, user_agent
from ..db import get_db, transaction
from ..domain.access_requests import (
    approve_access_request,
    deny_access_request,
    list_app_access_requests,
)
from ..domain.apps import leave_app, list_members, remove_member, update_member_role
from ..domain.audit import write_audit
from ..domain.instance_settings import current_setting
from ..domain.invitations import create_invitation, list_invitations, revoke_invitation
from ..domain.users import get_user
from ..errors import ApiError
from . import web_login_required
from .apps import load_web_app

web_access = Blueprint("web_access", __name__)


@web_access.get("/a/<slug>/access")
@web_login_required
def access(slug: str):
    connection = get_db()
    app_data, membership = load_web_app(connection, slug, "app.members.read")
    active_tab = request.args.get("tab", "people")
    if active_tab not in {"people", "pending", "requests"}:
        active_tab = "people"
    requests = []
    if active_tab == "requests":
        for item in list_app_access_requests(connection, app_data["id"], status="pending"):
            user = get_user(connection, item["user_id"])
            requests.append(
                {
                    **item,
                    "display_name": user["display_name"] if user else "",
                    "email": user["email"] if user else "",
                }
            )
    return render_template(
        "apps/access.html",
        app=app_data,
        membership=membership,
        active_tab=active_tab,
        members=list_members(connection, app_data["id"]),
        invitations=(
            list_invitations(connection, app_data["id"], pending_only=True)
            if active_tab == "pending"
            else []
        ),
        requests=requests,
    )


@web_access.post("/a/<slug>/invitations")
@web_login_required
def create_invite(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.invite")
    try:
        with transaction(connection):
            invitation, _raw, invite_url = create_invitation(
                connection,
                app_data["id"],
                user["id"],
                request.form.get("email"),
                request.form.get("role", "member"),
                base_url=str(current_setting("BASE_URL", "http://127.0.0.1:8080")),
                lifetime_days=int(current_setting("INVITATION_LIFETIME_DAYS", 7)),
            )
            write_audit(
                connection,
                user["id"],
                "invitation.created",
                "invitation",
                invitation["id"],
                app_id=app_data["id"],
                details={"email": invitation["email"], "role": invitation["role"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/access?tab=pending")
    flash(f"Invitation link for {invitation['email']}: {invite_url}", "success")
    return redirect(f"/a/{slug}/access?tab=pending")


@web_access.post("/a/<slug>/invitations/<invitation_id>/revoke")
@web_login_required
def revoke_invite(slug: str, invitation_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.invite")
    try:
        with transaction(connection):
            revoked = revoke_invitation(connection, app_data["id"], invitation_id)
            write_audit(
                connection,
                user["id"],
                "invitation.revoked",
                "invitation",
                revoked["id"],
                app_id=app_data["id"],
                details={"email": revoked["email"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/access?tab=pending")
    flash("Invitation revoked.", "success")
    return redirect(f"/a/{slug}/access?tab=pending")


@web_access.post("/a/<slug>/members/<user_id>/role")
@web_login_required
def member_role(slug: str, user_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.members.manage")
    try:
        with transaction(connection):
            member = update_member_role(
                connection, app_data["id"], user["id"], user_id, request.form.get("role")
            )
            write_audit(
                connection,
                user["id"],
                "membership.role_updated",
                "membership",
                user_id,
                app_id=app_data["id"],
                details={"user_id": user_id, "role": member["role"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/access?tab=people")
    flash("Role updated.", "success")
    return redirect(f"/a/{slug}/access?tab=people")


@web_access.post("/a/<slug>/members/<user_id>/remove")
@web_login_required
def member_remove(slug: str, user_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.members.manage")
    try:
        with transaction(connection):
            removed = remove_member(connection, app_data["id"], user["id"], user_id)
            write_audit(
                connection,
                user["id"],
                "membership.removed",
                "membership",
                user_id,
                app_id=app_data["id"],
                details={"user_id": user_id, "role": removed["role"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/access?tab=people")
    flash("Member removed.", "success")
    return redirect(f"/a/{slug}/access?tab=people")


@web_access.post("/a/<slug>/leave")
@web_login_required
def leave(slug: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.read")
    try:
        with transaction(connection):
            leave_app(connection, app_data["id"], user["id"])
            write_audit(
                connection,
                user["id"],
                "membership.left",
                "membership",
                user["id"],
                app_id=app_data["id"],
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/access?tab=people")
    flash(f"Left {app_data['name']}.", "success")
    return redirect("/apps")


@web_access.post("/a/<slug>/access-requests/<request_id>/approve")
@web_login_required
def approve_request(slug: str, request_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.members.manage")
    try:
        with transaction(connection):
            item = approve_access_request(connection, app_data["id"], request_id, user["id"])
            write_audit(
                connection,
                user["id"],
                "access_request.approved",
                "app_access_request",
                item["id"],
                app_id=app_data["id"],
                details={"user_id": item["user_id"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/access?tab=requests")
    flash("Access request approved.", "success")
    return redirect(f"/a/{slug}/access?tab=requests")


@web_access.post("/a/<slug>/access-requests/<request_id>/deny")
@web_login_required
def deny_request(slug: str, request_id: str):
    user = current_user()
    assert user is not None
    connection = get_db()
    app_data, _membership = load_web_app(connection, slug, "app.members.manage")
    try:
        with transaction(connection):
            item = deny_access_request(connection, app_data["id"], request_id, user["id"])
            write_audit(
                connection,
                user["id"],
                "access_request.denied",
                "app_access_request",
                item["id"],
                app_id=app_data["id"],
                details={"user_id": item["user_id"]},
                ip_address=client_ip(),
                user_agent=user_agent(),
            )
    except ApiError as error:
        flash(error.message, "error")
        return redirect(f"/a/{slug}/access?tab=requests")
    flash("Access request denied.", "success")
    return redirect(f"/a/{slug}/access?tab=requests")
