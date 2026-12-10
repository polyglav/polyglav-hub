from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from flask import Response, g, jsonify


def response_meta(extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    meta: dict[str, Any] = {"request_id": str(g.get("request_id", ""))}
    if extra:
        meta.update(extra)
    return meta


def success(
    data: Any,
    status: int = 200,
    meta: Mapping[str, Any] | None = None,
) -> tuple[Response, int]:
    response = jsonify({"data": data, "meta": response_meta(meta)})
    return response, status
