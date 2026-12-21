from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from flask import Flask, g
from jinja2 import ChoiceLoader
from werkzeug.middleware.proxy_fix import ProxyFix

from . import __version__
from .api import api_bp
from .api.access_requests import access_requests_api
from .api.account import account_api
from .api.app_definitions import app_definitions_api
from .api.app_packages import app_packages_api
from .api.app_settings import app_settings_api
from .api.apps import apps_api
from .api.auth import auth_api
from .api.comments import comments_api
from .api.dashboard import dashboard_api
from .api.extensions import extensions_api
from .api.files import files_api
from .api.health import root_bp
from .api.hub_admin import hub_admin_api
from .api.instance import instance_api
from .api.invitations import invitations_api
from .api.members import members_api
from .api.notifications import notifications_api
from .api.portability import portability_api
from .api.revisions import revisions_api
from .api.search import search_api
from .api.tokens import tokens_api
from .api.trash import trash_api
from .api.uninstall import uninstall_api
from .auth import (
    current_app_instance,
    current_membership,
    current_user,
    has_app_permission,
    init_auth,
)
from .config import load_config
from .csrf import current_csrf_token
from .csrf import init_csrf
from .domain.instance_settings import init_instance_settings
from .db import get_db, init_app as init_db
from .errors import register_error_handlers
from .extensions.context import ExtensionRegistry
from .extensions.runtime import load_extensions
from .extensions.templates import PackageTemplateLoader
from .domain.apps import list_apps_for_user
from .i18n import init_i18n
from .extensions.runtime import package_is_active
from .logging import configure_logging
from .middleware import register_request_hooks
from .security import register_security_headers
from .web.access import web_access
from .web.app_settings import web_app_settings
from .web.apps import web_apps
from .web.account import web_account
from .web.auth import web_auth
from .web.dashboard import web_dashboard
from .web.invitations import web_invitations
from .web.packages import web_packages
from .web.screens import web_screens
from .web.settings import web_settings
from .web.package_assets import package_assets


def _resolve_path(value: str) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def create_app(config: Mapping[str, Any] | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(load_config())
    if config is not None:
        app.config.update(config)
    if app.config.get("TRUST_PROXY_HEADERS"):
        app.wsgi_app = ProxyFix(
            app.wsgi_app,
            x_for=1,
            x_proto=1,
            x_host=1,
            x_port=0,
            x_prefix=0,
        )
    app.extensions["extensions"] = ExtensionRegistry()
    app.jinja_loader = ChoiceLoader(
        [app.jinja_loader, PackageTemplateLoader(app.extensions["extensions"])]
    )
    app.json.sort_keys = False
    app.config["VERSION"] = __version__
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = bool(app.config.get("SESSION_COOKIE_SECURE"))

    data_dir = _resolve_path(str(app.config["DATA_DIR"]))
    data_dir.mkdir(parents=True, exist_ok=True)
    app.config["DATA_DIR"] = str(data_dir)
    app.config["DATABASE"] = str(_resolve_path(str(app.config["DATABASE"])))

    configure_logging(app)
    init_i18n(app)
    init_db(app)
    init_instance_settings(app)
    init_auth(app)
    init_csrf(app)
    register_request_hooks(app)
    register_error_handlers(app)
    register_security_headers(app)
    app.register_blueprint(api_bp)
    app.register_blueprint(auth_api)
    app.register_blueprint(account_api)
    app.register_blueprint(tokens_api)
    app.register_blueprint(instance_api)
    app.register_blueprint(hub_admin_api)
    app.register_blueprint(invitations_api)
    app.register_blueprint(access_requests_api)
    app.register_blueprint(apps_api)
    app.register_blueprint(app_definitions_api)
    app.register_blueprint(app_settings_api)
    app.register_blueprint(app_packages_api)
    app.register_blueprint(dashboard_api)
    app.register_blueprint(files_api)
    app.register_blueprint(comments_api)
    app.register_blueprint(notifications_api)
    app.register_blueprint(search_api)
    app.register_blueprint(revisions_api)
    app.register_blueprint(trash_api)
    app.register_blueprint(portability_api)
    app.register_blueprint(uninstall_api)
    app.register_blueprint(members_api)
    app.register_blueprint(extensions_api)
    app.register_blueprint(web_auth)
    app.register_blueprint(web_account)
    app.register_blueprint(web_apps)
    app.register_blueprint(web_app_settings)
    app.register_blueprint(web_access)
    app.register_blueprint(web_packages)
    app.register_blueprint(web_settings)
    app.register_blueprint(web_screens)
    app.register_blueprint(web_dashboard)
    app.register_blueprint(web_invitations)
    app.register_blueprint(package_assets)
    app.register_blueprint(root_bp)
    app.extensions["extensions"].set_active_checker(
        lambda package_key: package_is_active(get_db(), package_key)
    )

    def slot_package_keys(app_data: dict[str, Any] | None) -> set[str] | None:
        if not app_data or not app_data.get("id"):
            return None
        app_id = str(app_data["id"])
        cached = getattr(g, "_extension_slot_packages", None)
        if isinstance(cached, tuple) and cached[0] == app_id:
            return cached[1]
        from .extensions.dependencies import app_package_keys

        keys = app_package_keys(get_db(), app_id)
        g._extension_slot_packages = (app_id, keys)
        return keys

    def extension_slot(name: str, extra: dict[str, Any] | None = None):
        app_data = current_app_instance()
        context = {
            "app": app_data,
            "membership": current_membership(),
            "user": current_user(),
            "route": {},
        }
        if extra:
            context.update(extra)
        return app.extensions["extensions"].render_slot(
            name, context, package_keys=slot_package_keys(app_data)
        )

    def extension_component(name: str, extra: dict[str, Any] | None = None):
        context = {
            "app": current_app_instance(),
            "membership": current_membership(),
            "user": current_user(),
        }
        if extra:
            context.update(extra)
        return app.extensions["extensions"].render_component(name, context)

    def extension_global_slot(name: str, extra: dict[str, Any] | None = None):
        context = {
            "app": current_app_instance(),
            "membership": current_membership(),
            "user": current_user(),
            "route": {},
        }
        if extra:
            context.update(extra)
        return app.extensions["extensions"].render_slot(name, context, package_keys=None)

    from .domain.time_format import format_datetime

    def can_hub(permission: str) -> bool:
        user = current_user()
        if user is None:
            return False
        from .domain.hub_permissions import hub_can

        try:
            return hub_can(get_db(), str(user["id"]), permission)
        except sqlite3.Error:
            return False

    app.jinja_env.globals.update(
        format_time=format_datetime,
        extension_slot=extension_slot,
        extension_global_slot=extension_global_slot,
        extension_component=extension_component,
        current_user=current_user,
        current_app_instance=current_app_instance,
        current_membership=current_membership,
        can=has_app_permission,
        can_hub=can_hub,
        csrf_token=current_csrf_token,
    )

    @app.context_processor
    def inject_shell_context() -> dict[str, Any]:
        user = current_user()
        if not user:
            return {
                "nav_apps": [],
                "current_app_icon": "layers",
                "unread_notifications": 0,
                "header_notifications": [],
            }
        from .extensions.catalog import get_app_definition, get_package

        connection = get_db()
        apps = []
        for item in list_apps_for_user(connection, user["id"]):
            data = dict(item)
            definition = get_app_definition(connection, str(data.get("definition_key") or ""))
            package = (
                get_package(connection, str(definition["package_key"])) if definition else None
            )
            data["icon"] = str(definition["icon"]) if definition else "layers"
            data["package_name"] = str(package["name"]) if package else None
            apps.append(data)
        active_app = current_app_instance()
        current_icon = "layers"
        if active_app:
            current_icon = next(
                (str(item["icon"]) for item in apps if item["id"] == active_app.get("id")),
                "layers",
            )
        try:
            from .domain.notifications import list_notifications, unread_count

            unread = unread_count(connection, user["id"])
            recent = list_notifications(connection, user["id"], limit=5)
        except sqlite3.Error:
            unread = 0
            recent = []
        return {
            "nav_apps": apps,
            "current_app_icon": current_icon,
            "unread_notifications": unread,
            "header_notifications": recent,
        }

    if Path(app.config["DATABASE"]).exists():
        with app.app_context():
            try:
                load_extensions(app)
            except Exception as error:  # noqa: BLE001 - isolate package startup
                app.extensions["extensions"].errors.append(
                    {"package_key": "", "message": f"Unable to load extensions: {error}"}
                )
    return app
