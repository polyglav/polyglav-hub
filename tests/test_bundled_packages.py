from __future__ import annotations

from pathlib import Path

from polyglav_hub.extensions import discovery
from polyglav_hub.extensions.manifest import load_package_manifest
from polyglav_hub.extensions.sync import sync_catalog


def test_bundled_module_packages_discover_from_installed_distributions(db, monkeypatch) -> None:
    entries = []
    for name, module_name in (("blocks", "polyglav_blocks"), ("pages", "polyglav_pages")):
        module = __import__(module_name)
        entries.append(
            type(
                "EntryPoint",
                (),
                {
                    "name": name,
                    "dist": type("Dist", (), {"name": "polyglav-hub"})(),
                    "load": staticmethod(lambda manifest=module.MANIFEST: manifest),
                },
            )()
        )
    monkeypatch.setattr(discovery.importlib.metadata, "entry_points", lambda **kwargs: entries)
    result = discovery.discover_packages([], kernel_version="0.9.0")
    assert result.errors == []
    assert [item.manifest["key"] for item in result.packages] == ["blocks", "pages"]
    assert result.packages[0].manifest["modules"][0]["key"] == "blocks"
    assert result.packages[1].manifest["modules"][0]["depends_on"] == {"blocks": ">=0.1.0"}
    assert result.packages[1].manifest["apps"] == []
    assert all(item.source == "distribution" for item in result.packages)
    synced = sync_catalog(db, [], kernel_version="0.9.0")
    assert synced["errors"] == []
    assert sorted(synced["packages"]) == ["blocks", "pages"]


def test_manifest_paths_exist_inside_package_directories() -> None:
    for module_name in ("polyglav_blocks", "polyglav_pages"):
        module = __import__(module_name)
        manifest_path = Path(module.MANIFEST)
        assert manifest_path.is_file()
        manifest = load_package_manifest(manifest_path)
        assert manifest["kernel_version"] == ">=0.6.0,<1.0"
