"""Small datetime helpers. Avoids repeated `replace(hour=0, ...)` chains."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo


def start_of_local_day(when: datetime, tz: ZoneInfo) -> datetime:
    """Midnight of the local day containing `when`, returned in UTC."""
    return when.astimezone(tz).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


def end_of_local_day(when: datetime, tz: ZoneInfo) -> datetime:
    """23:59:59 of the local day containing `when`, returned in UTC."""
    return when.astimezone(tz).replace(hour=23, minute=59, second=59, microsecond=0).astimezone(UTC)
