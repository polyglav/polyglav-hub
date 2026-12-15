from __future__ import annotations

from pathlib import Path

from jinja2 import BaseLoader, TemplateNotFound
from jinja2.loaders import split_template_path


class PackageTemplateLoader(BaseLoader):
    """Load namespaced templates from active extension packages."""

    def __init__(self, registry) -> None:
        self.registry = registry

    def get_source(self, environment, template):
        for entry in self.registry.active_template_namespaces():
            prefix = entry["namespace"] + "/"
            if not template.startswith(prefix):
                continue
            relative = template[len(prefix) :]
            try:
                parts = split_template_path(relative)
            except TemplateNotFound:
                continue
            directory = Path(entry["directory"]).resolve()
            candidate = directory.joinpath(*parts).resolve()
            if directory not in candidate.parents or not candidate.is_file():
                continue
            try:
                source = candidate.read_text(encoding="utf-8")
            except OSError:
                continue
            mtime = candidate.stat().st_mtime
            return source, str(candidate), lambda: candidate.stat().st_mtime == mtime
        raise TemplateNotFound(template)

    def list_templates(self):
        names = []
        for entry in self.registry.active_template_namespaces():
            directory = Path(entry["directory"])
            if not directory.is_dir():
                continue
            for path in directory.rglob("*.html"):
                names.append(entry["namespace"] + "/" + path.relative_to(directory).as_posix())
        return sorted(set(names))
