from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.discovery import PACKAGE_ENTRY_POINT_GROUP, discover_packages


def write_package(root: Path, manifest: dict, *, name: str = "manifest.json") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def module_manifest(key: str = "blocks", version: str = "1.0.0", **overrides):
    data = {
        "key": key,
        "name": key.title(),
        "version": version,
        "api_version": 1,
        "kernel_version": ">=0.3.0,<0.10.0",
        "entry": "entry.py:register",
        "modules": [{"key": key, "name": key.title(), "version": version}],
    }
    data.update(overrides)
    return data


def app_manifest(key: str = "pages", slug: str = "pages", version: str = "1.0.0", **overrides):
    data = {
        "key": f"{key}-app",
        "name": f"{key.title()} App",
        "version": version,
        "api_version": 1,
        "kernel_version": ">=0.3.0,<0.10.0",
        "entry": "entry.py:register",
        "apps": [
            {
                "key": key,
                "slug": slug,
                "name": key.title(),
                "version": version,
                "depends_on": {"blocks": ">=1.0.0,<2.0.0"},
            }
        ],
    }
    data.update(overrides)
    return data


def test_discovers_explicit_local_packages_without_scanning_cwd(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    packages = tmp_path / "packages"
    write_package(packages / "blocks", module_manifest())
    write_package(packages / "pages-app", app_manifest())
    monkeypatch.chdir(tmp_path)
    (tmp_path / "manifest.json").write_text(json.dumps(module_manifest("ignored")), encoding="utf-8")
    result = discover_packages([str(packages)], kernel_version="0.3.0")
    assert result.errors == []
    assert [item.manifest["key"] for item in result.packages] == ["blocks", "pages-app"]
    assert all(item.source == "local" for item in result.packages)
    assert all(item.manifest["source"] == "local" for item in result.packages)
    assert result.packages[0].root == packages / "blocks"
    assert result.packages[0].manifest["modules"][0]["key"] == "blocks"
    assert result.packages[1].manifest["apps"][0]["slug"] == "pages"


def test_discovers_installed_distribution_entry_points(tmp_path: Path, monkeypatch) -> None:
    path = write_package(tmp_path / "dist" / "blocks", module_manifest())
    calls = []

    class EntryPoint:
        name = "blocks"
        dist = SimpleNamespace(name="polyglav-hub-blocks", version="1.0.0")

        def load(self):
            return path

    def fake_entry_points(*, group: str):
        calls.append(group)
        return [EntryPoint()]

    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", fake_entry_points)
    result = discover_packages([], kernel_version="0.3.0")
    assert calls == [PACKAGE_ENTRY_POINT_GROUP]
    assert result.errors == []
    package = result.packages[0]
    assert package.source == "distribution"
    assert package.distribution == "polyglav-hub-blocks"
    assert package.manifest["distribution"] == "polyglav-hub-blocks"
    assert package.manifest_path == path


def test_invalid_entry_point_and_manifest_are_reported(tmp_path: Path, monkeypatch) -> None:
    class BrokenEntryPoint:
        name = "broken"
        dist = None

        def load(self):
            raise ImportError("missing module")

    monkeypatch.setattr(
        discovery.importlib.metadata,
        "entry_points",
        lambda **kwargs: [BrokenEntryPoint()],
    )
    local = tmp_path / "local"
    local.mkdir()
    (local / "manifest.json").write_text("{", encoding="utf-8")
    bad = tmp_path / "bad"
    write_package(bad, module_manifest(api_version=99))
    result = discover_packages([str(local), str(bad)], kernel_version="0.3.0")
    codes = [error["code"] for error in result.errors]
    assert codes == ["invalid_distribution_entry", "invalid_manifest", "invalid_manifest"]
    assert result.packages == []


def test_duplicate_and_incompatible_packages_rejected(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    root = tmp_path / "packages"
    write_package(root / "one", module_manifest())
    write_package(root / "two", module_manifest())
    write_package(root / "three", module_manifest("incompatible", kernel_version=">=9.0.0"))
    write_package(root / "four", module_manifest("another", kernel_version="bad constraint"))
    result = discover_packages([str(root)], kernel_version="0.3.0")
    assert [item.manifest["key"] for item in result.packages] == ["blocks"]
    codes = [error["code"] for error in result.errors]
    assert codes.count("duplicate_package") == 1
    assert codes.count("incompatible_kernel") == 1
    assert codes.count("invalid_manifest") == 1


def test_duplicate_component_keys_and_slugs_rejected(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: [])
    root = tmp_path / "packages"
    first = module_manifest("mod-one")
    first["modules"][0]["key"] = "shared"
    second = module_manifest("mod-two")
    second["modules"][0]["key"] = "shared"
    write_package(root / "one", first)
    write_package(root / "two", second)
    write_package(root / "app-one", app_manifest("one", "same-slug"))
    write_package(root / "app-two", app_manifest("two", "same-slug"))
    result = discover_packages([str(root)], kernel_version="0.3.0")
    codes = [error["code"] for error in result.errors]
    assert "duplicate_definition" in codes
    assert "duplicate_app_slug" in codes
    assert len(result.packages) == 2
