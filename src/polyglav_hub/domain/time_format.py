from __future__ import annotations

from datetime import datetime, timezone

from ..i18n import t


def _parse(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def format_datetime(
    value: str | None,
    style: str = "relative",
    *,
    locale: str = "en",
    now: datetime | None = None,
) -> str:
    parsed = _parse(value)
    if parsed is None:
        return str(value or "")
    if style == "absolute":
        pattern = t("time.absolute_format")
        return parsed.strftime(pattern)
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    delta = parsed - reference.astimezone(timezone.utc)
    future = delta.total_seconds() > 0
    seconds = abs(int(delta.total_seconds()))
    if seconds < 60:
        return t("time.just_now")
    units = (
        (31536000, "year", "years"),
        (2592000, "month", "months"),
        (604800, "week", "weeks"),
        (86400, "day", "days"),
        (3600, "hour", "hours"),
        (60, "minute", "minutes"),
    )
    for size, singular, plural in units:
        if seconds >= size:
            count = max(1, seconds // size)
            key = f"time.{'in_' if future else ''}{singular if count == 1 else plural}"
            if count == 1:
                key = f"time.{'in_' if future else ''}{singular}"
            else:
                key = f"time.{'in_' if future else ''}{plural}"
            return t(key, count=count)
    return t("time.just_now")
