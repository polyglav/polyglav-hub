from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from flask import Flask, abort, jsonify

LOCALES_DIR = Path(__file__).parent / "locales"


@lru_cache(maxsize=4)
def load_catalog(locale: str = "en") -> dict[str, str]:
    path = LOCALES_DIR / f"{locale}.json"
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as handle:
        data = json.load(handle)
    return {str(key): str(value) for key, value in data.items()}


def t(key: str, **kwargs: object) -> str:
    value = load_catalog().get(key, key)
    if kwargs:
        try:
            return value.format(**kwargs)
        except (KeyError, ValueError):
            return value
    return value


def init_i18n(app: Flask) -> None:
    app.jinja_env.globals["t"] = t

    @app.get("/locale/<locale>.json")
    def locale_catalog(locale: str):
        if locale != "en":
            abort(404)
        return jsonify(load_catalog(locale))
