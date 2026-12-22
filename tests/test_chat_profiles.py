from __future__ import annotations

import builtins
from pathlib import Path

from flask import Flask

from polyglav_chat import MANIFEST, services
from polyglav_hub.db import transaction
from polyglav_hub.domain.apps import install_app
from polyglav_hub.domain.users import create_user
from polyglav_hub.errors import ApiError
from polyglav_hub.migrations import apply_package_migrations


def test_profile_secret_storage_and_validation(app: Flask, db, tmp_path: Path) -> None:
    apply_package_migrations(db, "package:chat", Path(MANIFEST).parent / "migrations")
    with transaction(db):
        owner = create_user(db, "owner@example.com", "Owner", "a long password", is_admin=True)
        app_row = install_app(db, owner["id"], {"key": "chat", "name": "Chat", "slug": "chat-app", "version": "1.0.0"})
    with transaction(db):
        profile = services.get_profile(db, app_row["id"], data_dir=tmp_path)
        assert profile["mode"] == "read"
        assert profile["temperature"] == 0.7
        assert profile["max_tokens"] == 8192
        assert profile["reasoning"] == "auto"
        assert profile["api_key_configured"] is False
        updated = services.update_profile(
            db,
            app_row["id"],
            {
                "provider": "openai",
                "base_url": "https://api.example.com",
                "model": "gpt-test",
                "temperature": 0.4,
                "max_tokens": 1024,
                "mode": "write",
                "web_search": True,
                "system_prompt": "Be brief.",
            },
        )
        assert updated["provider"] == "openai" and updated["web_search"] is True
    services.set_secret(tmp_path, app_row["id"], "openai", "secret-value")
    secret_file = tmp_path / "secrets" / "apps" / app_row["id"] / ".config" / "polyglav" / "providers.json"
    assert secret_file.is_file()
    assert secret_file.stat().st_mode & 0o777 == 0o600
    assert "secret-value" in secret_file.read_text()
    profile = services.get_profile(db, app_row["id"], data_dir=tmp_path)
    assert profile["api_key_configured"] is True
    assert "secret-value" not in str(profile)
    assert services.check_profile_connection(profile, api_key_configured=True)["connected"] is True
    services.delete_secret(tmp_path, app_row["id"], "openai")
    assert services.get_profile(db, app_row["id"], data_dir=tmp_path)["api_key_configured"] is False
    with transaction(db):
        try:
            services.update_profile(db, app_row["id"], {"mode": "invalid"})
            assert False
        except ApiError as error:
            assert error.status == 422
        try:
            services.update_profile(db, app_row["id"], {"unknown": 1})
            assert False
        except ApiError as error:
            assert error.status == 422


def test_profile_secret_storage_without_agent_extra(
    app: Flask, db, tmp_path: Path, monkeypatch
) -> None:
    apply_package_migrations(db, "package:chat", Path(MANIFEST).parent / "migrations")
    with transaction(db):
        owner = create_user(db, "offline@example.com", "Offline", "a long password", is_admin=True)
        app_row = install_app(
            db, owner["id"], {"key": "chat", "name": "Chat", "slug": "offline-chat", "version": "1.0.0"}
        )
    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "polyglav" or name.startswith("polyglav."):
            raise ModuleNotFoundError("No module named 'polyglav'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    with transaction(db):
        services.update_profile(db, app_row["id"], {"provider": "openai", "model": "gpt-offline"})
    services.set_secret(tmp_path, app_row["id"], "openai", "offline-secret")
    secret_file = (
        tmp_path / "secrets" / "apps" / app_row["id"] / ".config" / "polyglav" / "providers.json"
    )
    assert secret_file.is_file()
    assert secret_file.stat().st_mode & 0o777 == 0o600
    assert "offline-secret" in secret_file.read_text(encoding="utf-8")
    assert services.get_profile(db, app_row["id"], data_dir=tmp_path)["api_key_configured"] is True
    services.delete_secret(tmp_path, app_row["id"], "openai")
    assert services.get_profile(db, app_row["id"], data_dir=tmp_path)["api_key_configured"] is False
