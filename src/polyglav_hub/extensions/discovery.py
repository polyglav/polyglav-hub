from __future__ import annotations

import importlib.metadata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import __version__
from .manifest import ManifestError, load_package_manifest, satisfies

PACKAGE_ENTRY_POINT_GROUP = "polyglav_hub.packages"


@dataclass(frozen=True)
class DiscoveredPackage:
    manifest: dict[str, Any]
    root: Path
    manifest_path: Path
    source: str
    distribution: str = ""


@dataclass
class DiscoveryResult:
    packages: list[DiscoveredPackage] = field(default_factory=list)
    errors: list[dict[str, Any]] = field(default_factory=list)


def _entry_manifest_path(target: Any) -> Path:
    if isinstance(target, (str, Path)):
        return Path(target).expanduser()
    raise TypeError("Package entry point must expose a manifest path")


def _error(result: DiscoveryResult, code: str, message: str, **extra: Any) -> None:
    entry: dict[str, Any] = {"code": code, "message": message}
    entry.update({key: value for key, value in extra.items() if value is not None})
    result.errors.append(entry)


def _candidate_manifests(root: Path) -> list[Path]:
    direct = root / "manifest.json"
    if direct.is_file():
        return [direct]
    if not root.is_dir():
        return []
    return sorted(
        child / "manifest.json"
        for child in root.iterdir()
        if child.is_dir() and (child / "manifest.json").is_file()
    )


def discover_packages(
    directories: list[str] | tuple[str, ...] | None = None,
    *,
    kernel_version: str = __version__,
) -> DiscoveryResult:
    result = DiscoveryResult()
    seen_packages: set[str] = set()
    seen_modules: set[str] = set()
    seen_apps: set[str] = set()
    seen_slugs: set[str] = set()

    def add_manifest(manifest_path: Path, *, source: str, distribution: str = "") -> None:
        try:
            manifest = load_package_manifest(manifest_path, source=source)
        except (OSError, UnicodeError, ManifestError) as error:
            _error(
                result,
                "invalid_manifest",
                str(error),
                path=str(manifest_path),
                source=source,
                distribution=distribution or None,
            )
            return
        key = manifest["key"]
        if key in seen_packages:
            _error(
                result,
                "duplicate_package",
                f"Duplicate package key: {key}",
                path=str(manifest_path),
                key=key,
                source=source,
            )
            return
        try:
            compatible = satisfies(kernel_version, manifest["kernel_version"])
            compatibility_message = (
                "Package kernel_version is incompatible with this hub"
            )
        except ManifestError as error:
            compatible = False
            compatibility_message = str(error)
        if not compatible:
            _error(
                result,
                "incompatible_kernel",
                compatibility_message,
                path=str(manifest_path),
                key=key,
                source=source,
            )
            return
        module_keys = [item["key"] for item in manifest["modules"]]
        app_keys = [item["key"] for item in manifest["apps"]]
        app_slugs = [item["slug"] for item in manifest["apps"]]
        duplicates = [
            *(key_value for key_value in module_keys if key_value in seen_modules),
            *(key_value for key_value in app_keys if key_value in seen_apps),
        ]
        if duplicates:
            _error(
                result,
                "duplicate_definition",
                f"Duplicate module or app key: {duplicates[0]}",
                path=str(manifest_path),
                key=key,
                source=source,
            )
            return
        duplicate_slugs = [slug for slug in app_slugs if slug in seen_slugs]
        if duplicate_slugs:
            _error(
                result,
                "duplicate_app_slug",
                f"Duplicate app slug: {duplicate_slugs[0]}",
                path=str(manifest_path),
                key=key,
                source=source,
            )
            return
        seen_packages.add(key)
        seen_modules.update(module_keys)
        seen_apps.update(app_keys)
        seen_slugs.update(app_slugs)
        manifest["distribution"] = distribution
        result.packages.append(
            DiscoveredPackage(
                manifest=manifest,
                root=manifest_path.parent,
                manifest_path=manifest_path,
                source=source,
                distribution=distribution,
            )
        )

    for entry_point in importlib.metadata.entry_points(group=PACKAGE_ENTRY_POINT_GROUP):
        distribution_name = str(getattr(entry_point, "dist", None) or "")
        if getattr(entry_point, "dist", None) is not None:
            distribution_name = str(entry_point.dist.name)
        try:
            manifest_path = _entry_manifest_path(entry_point.load())
        except Exception as error:  # noqa: BLE001 - trusted package loading is isolated
            _error(
                result,
                "invalid_distribution_entry",
                f"Cannot load {entry_point.name}: {error}",
                key=str(entry_point.name),
                source="distribution",
                distribution=distribution_name or None,
            )
            continue
        add_manifest(
            manifest_path,
            source="distribution",
            distribution=distribution_name,
        )

    for raw_dir in directories or []:
        root = Path(str(raw_dir)).expanduser()
        for manifest_path in _candidate_manifests(root):
            add_manifest(manifest_path, source="local")

    return result
