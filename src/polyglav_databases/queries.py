from __future__ import annotations

import csv
import io
import sqlite3
from typing import Any

from polyglav_hub.errors import ApiError

from . import services


def _field_type(field: str, attrs: dict[str, dict[str, Any]]) -> tuple[str, dict[str, Any] | None]:
    if field == "title":
        return "text", None
    attr = attrs.get(field)
    if attr is None:
        raise ApiError("validation_error", f"Unknown field: {field}", 422, {"field": "field"})
    return str(attr["type"]), attr


def _raw_field(raw: dict[str, Any], field: str, attr_type: str) -> Any:
    if field == "title":
        return raw["title"]
    if attr_type in {"relation"}:
        return raw["relations"].get(field, [])
    if attr_type == "page_reference":
        return raw["page_references"].get(field, [])
    if attr_type == "multi_select":
        value = raw["scalar"].get(field)
        return value if isinstance(value, list) else []
    return raw["scalar"].get(field)


def _is_empty(value: Any, attr_type: str) -> bool:
    if attr_type in {"relation", "page_reference", "multi_select"}:
        return not value
    if attr_type == "checkbox":
        return value is None
    return value is None or value == ""


def _matches_filter(raw: dict[str, Any], filter_item: dict[str, Any], attrs: dict[str, dict[str, Any]]) -> bool:
    field = str(filter_item["field"])
    attr_type, _attr = _field_type(field, attrs)
    operator = str(filter_item["operator"])
    expected = filter_item.get("value")
    value = _raw_field(raw, field, attr_type)
    if operator == "is_empty":
        return _is_empty(value, attr_type)
    if operator == "is_not_empty":
        return not _is_empty(value, attr_type)
    if attr_type == "text":
        actual = "" if value is None else str(value)
        wanted = str(expected or "")
        if operator == "is":
            return actual.casefold() == wanted.casefold()
        if operator == "is_not":
            return actual.casefold() != wanted.casefold()
        if operator == "contains":
            return wanted.casefold() in actual.casefold()
        if operator == "not_contains":
            return wanted.casefold() not in actual.casefold()
    elif attr_type == "number":
        if value is None or value == "":
            return False
        actual_number = float(value)
        wanted_number = float(expected)
        if operator == "is":
            return actual_number == wanted_number
        if operator == "is_not":
            return actual_number != wanted_number
        if operator == "greater_than":
            return actual_number > wanted_number
        if operator == "greater_than_or_equal":
            return actual_number >= wanted_number
        if operator == "less_than":
            return actual_number < wanted_number
        if operator == "less_than_or_equal":
            return actual_number <= wanted_number
    elif attr_type == "checkbox":
        actual_bool = bool(value) if value is not None else False
        return actual_bool == bool(expected)
    elif attr_type == "date":
        if not value:
            return False
        actual_date = str(value)
        wanted_date = str(expected)
        if operator == "is":
            return actual_date == wanted_date
        if operator == "is_before":
            return actual_date < wanted_date
        if operator == "is_after":
            return actual_date > wanted_date
        if operator == "is_on_or_before":
            return actual_date <= wanted_date
        if operator == "is_on_or_after":
            return actual_date >= wanted_date
    elif attr_type == "select":
        actual_select = "" if value is None else str(value)
        if operator == "is":
            return actual_select == str(expected)
        if operator == "is_not":
            return actual_select != str(expected)
    elif attr_type == "multi_select":
        values = [str(item) for item in value]
        if operator == "contains":
            return str(expected) in values
        if operator == "not_contains":
            return str(expected) not in values
    elif attr_type == "relation":
        values = [str(item) for item in value]
        if operator == "has_record":
            return str(expected) in values
    elif attr_type == "page_reference":
        if operator == "has_page":
            wanted_app = str((expected or {}).get("app_id") or "")
            wanted_page = str((expected or {}).get("page_id") or "")
            return any(
                str(item.get("app_id") or "") == wanted_app
                and str(item.get("page_id") or "") == wanted_page
                for item in value
            )
    return False


def _sort_key(record: dict[str, Any], attr_type: str, field: str) -> tuple[int, Any]:
    if field == "title":
        return (0, str(record.get("title") or "").casefold())
    value = (record.get("values") or {}).get(field)
    if value is None or value == "" or value == []:
        return (1, "")
    if attr_type == "number":
        return (0, float(value))
    if attr_type == "checkbox":
        return (0, int(bool(value)))
    if attr_type in {"relation", "page_reference"}:
        titles = []
        for item in value:
            if isinstance(item, dict) and not item.get("unavailable") and item.get("title"):
                titles.append(str(item["title"]).casefold())
        return (0, titles[0] if titles else "")
    if attr_type == "multi_select":
        return (0, ", ".join(str(item).casefold() for item in value))
    return (0, str(value).casefold())


def _effective_query(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    view_id: str | None,
    filters: Any,
    sorts: Any,
    attrs: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, str]]]:
    attr_map = services._attribute_map(attrs)
    view: dict[str, Any] | None = None
    view_filters: Any = []
    view_sorts: Any = []
    if view_id:
        row = services.require_view(connection, app_id, database_id, view_id)
        view = services.view_dict(row) or {}
        view_filters = view["config"].get("filters", [])
        view_sorts = view["config"].get("sorts", [])
    raw_filters = view_filters if filters is None else filters
    raw_sorts = view_sorts if sorts is None else sorts
    if not isinstance(raw_filters, list) or len(raw_filters) > 20:
        raise ApiError("validation_error", "Filters must be a list of up to 20 items", 422)
    if not isinstance(raw_sorts, list):
        raise ApiError("validation_error", "Sorts must be a list", 422)
    clean_filters = [services._validate_filter(connection, app_id, attr_map, item) for item in raw_filters]
    clean_sorts = services._validate_sorts(attr_map, raw_sorts)
    return view, clean_filters, clean_sorts


def select_records(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    actor_id: str,
    *,
    view_id: str | None = None,
    filters: Any = None,
    sorts: Any = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    services.require_database(connection, app_id, database_id)
    attrs = services.list_attributes(connection, app_id, database_id)
    attr_map = services._attribute_map(attrs)
    view, clean_filters, clean_sorts = _effective_query(
        connection, app_id, database_id, view_id, filters, sorts, attrs
    )
    raw_records = services.load_raw_records(connection, app_id, database_id)
    filtered = [
        raw
        for raw in raw_records
        if all(_matches_filter(raw, filter_item, attr_map) for filter_item in clean_filters)
    ]
    resolved = [
        services.serialize_record(connection, app_id, raw, attrs, actor_id)
        for raw in filtered
    ]
    for sort_item in reversed(clean_sorts):
        field = str(sort_item["field"])
        attr_type, _attr = _field_type(field, attr_map)
        resolved.sort(
            key=lambda record, f=field, t=attr_type: _sort_key(record, t, f),
            reverse=str(sort_item["direction"]) == "desc",
        )
    return resolved, view


def query_records(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    actor_id: str,
    *,
    view_id: str | None = None,
    filters: Any = None,
    sorts: Any = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    clean_limit = max(1, min(int(limit), 200))
    clean_offset = max(0, int(offset))
    records, view = select_records(
        connection,
        app_id,
        database_id,
        actor_id,
        view_id=view_id,
        filters=filters,
        sorts=sorts,
    )
    total = len(records)
    return {
        "records": records[clean_offset : clean_offset + clean_limit],
        "total": total,
        "limit": clean_limit,
        "offset": clean_offset,
        "view": view,
    }


def _csv_text(value: Any) -> str:
    text = str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{text}"
    return text


def csv_text_cell(value: Any) -> str:
    return _csv_text(value)


def csv_cell(attribute: dict[str, Any] | None, value: Any, *, title: bool = False) -> str:
    if value is None:
        return ""
    if title or attribute is None:
        return _csv_text(value)
    attr_type = str(attribute["type"])
    if attr_type == "checkbox":
        return "true" if bool(value) else "false"
    if attr_type in {"number", "text", "date", "datetime", "select"}:
        return _csv_text(value)
    if attr_type in {"date_range", "datetime_range"}:
        if isinstance(value, dict):
            return f"{value.get('start', '')} / {value.get('end', '')}"
        return _csv_text(value)
    if attr_type == "multi_select":
        return "; ".join(_csv_text(item) for item in value)
    if attr_type in {"relation", "page_reference"}:
        labels = []
        for item in value:
            if isinstance(item, dict):
                if item.get("unavailable"):
                    labels.append("Unavailable")
                else:
                    labels.append(_csv_text(item.get("title") or ""))
        return "; ".join(labels)
    return _csv_text(value)


def export_csv(
    connection: sqlite3.Connection,
    app_id: str,
    database_id: str,
    actor_id: str,
    *,
    view_id: str | None = None,
    filters: Any = None,
    sorts: Any = None,
) -> str:
    records, _view = select_records(
        connection,
        app_id,
        database_id,
        actor_id,
        view_id=view_id,
        filters=filters,
        sorts=sorts,
    )
    attrs = services.list_attributes(connection, app_id, database_id)
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\r\n")
    writer.writerow(["Title", *[str(attr["name"]) for attr in attrs]])
    for record in records:
        row = [csv_cell(None, record["title"], title=True)]
        values = record.get("values") or {}
        for attr in attrs:
            row.append(csv_cell(attr, values.get(str(attr["key"]))))
        writer.writerow(row)
    return output.getvalue()
