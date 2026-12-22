from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ProviderSecretStore:
    FILENAME = "providers.json"

    def __init__(self, global_dir: str | Path) -> None:
        self.global_dir = Path(global_dir).resolve()
        self.path = self.global_dir / ".config" / "polyglav" / self.FILENAME
        self._entries: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        self._entries = {}
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._entries = {}
            return
        if not isinstance(data, dict):
            return
        for name, raw in data.items():
            if not isinstance(raw, dict):
                continue
            provider = str(raw.get("provider") or name)
            self._entries[str(name)] = {
                "provider": provider,
                "base_url": str(raw.get("base_url") or ""),
                "api_key": str(raw.get("api_key") or ""),
                "added_at": str(raw.get("added_at") or ""),
                "last_used": str(raw.get("last_used") or ""),
            }

    def _save(self) -> None:
        directory = self.path.parent
        directory.mkdir(parents=True, exist_ok=True)
        try:
            directory.chmod(0o700)
        except OSError:
            pass
        temporary = self.path.with_suffix(".json.tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(self._entries, indent=2))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
        except Exception:
            try:
                temporary.unlink()
            except OSError:
                pass
            raise
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def api_key_for(self, provider: str) -> str:
        entry = self._entries.get(str(provider or "").strip())
        return str(entry.get("api_key") or "") if entry is not None else ""

    def put(
        self,
        provider: str,
        base_url: str = "",
        api_key: str = "",
        *,
        touch: bool = True,
    ) -> None:
        name = str(provider or "").strip()
        if not name:
            return
        now = _now()
        entry = self._entries.get(name)
        if entry is None:
            entry = {
                "provider": name,
                "base_url": "",
                "api_key": "",
                "added_at": now,
                "last_used": now,
            }
            self._entries[name] = entry
        if base_url:
            entry["base_url"] = str(base_url)
        if api_key:
            entry["api_key"] = str(api_key)
        if touch:
            entry["last_used"] = now
        self._save()

    def remove(self, provider: str) -> bool:
        name = str(provider or "").strip()
        if name not in self._entries:
            return False
        del self._entries[name]
        self._save()
        return True
