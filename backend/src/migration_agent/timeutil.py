"""Shared timestamp serialization helpers."""

from __future__ import annotations

from datetime import UTC, datetime


def iso_utc(value: datetime | None) -> str | None:
    """Serialize a datetime as ISO 8601 with an explicit UTC offset.

    SQLite returns naive datetimes even for UTC-stored values; treating naive
    values as UTC keeps API output consistent across SQLite and PostgreSQL.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()
