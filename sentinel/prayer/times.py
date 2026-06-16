"""Prayer time fetcher — Aladhan API with local DB cache.

Aladhan: free, no key required. https://aladhan.com/prayer-times-api
We cache one row per (date_local, prayer_name). Refetch is idempotent because
of the unique constraint — existing rows are updated only if the time shifted
(e.g. method change).

Offline behavior: if the network call fails, we just don't extend the cache.
Whatever's already in the DB still drives reminders + the study scheduler.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import Any

import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.config import PrayerConfig, Settings, load_settings
from sentinel.db.models import PrayerTime

logger = logging.getLogger(__name__)

PRAYER_NAMES = ("Fajr", "Dhuhr", "Asr", "Maghrib", "Isha")
ALADHAN_URL = "https://api.aladhan.com/v1/timings/{date}"


def _fetch_day(d: date, cfg: PrayerConfig) -> dict[str, str] | None:
    params = {
        "latitude": cfg.lat,
        "longitude": cfg.lon,
        "method": cfg.method,
        "school": cfg.madhab,
    }
    url = ALADHAN_URL.format(date=d.strftime("%d-%m-%Y"))
    try:
        resp = requests.get(url, params=params, timeout=15)
        resp.raise_for_status()
        body: dict[str, Any] = resp.json()
        timings = body["data"]["timings"]
        return {name: timings[name] for name in PRAYER_NAMES}
    except Exception as e:
        logger.warning("aladhan fetch failed for %s: %s", d, e)
        return None


def fetch_range(
    session: Session,
    *,
    start: date | None = None,
    days: int | None = None,
    settings: Settings | None = None,
) -> int:
    """Cache prayer times for `days` days starting at `start` (local date).
    Returns count of rows added or updated."""
    settings = settings or load_settings()
    cfg = settings.prayer
    if not cfg.enabled:
        return 0
    tz = settings.timezone
    if start is None:
        start = datetime.now(tz).date()
    if days is None:
        days = cfg.fetch_days_ahead

    method_key = f"aladhan/m{cfg.method}/s{cfg.madhab}"
    touched = 0

    for i in range(days):
        d = start + timedelta(days=i)
        timings = _fetch_day(d, cfg)
        if timings is None:
            continue
        for name in PRAYER_NAMES:
            hhmm = timings[name].split(" ")[0]  # "05:23 (CDT)" → "05:23"
            hh, mm = (int(x) for x in hhmm.split(":"))
            local_dt = datetime(d.year, d.month, d.day, hh, mm, tzinfo=tz)
            utc_dt = local_dt.astimezone(tz=__import__("datetime").timezone.utc)

            existing = session.scalar(
                select(PrayerTime).where(
                    PrayerTime.date_local == d,
                    PrayerTime.name == name.lower(),
                )
            )
            if existing is None:
                session.add(
                    PrayerTime(
                        date_local=d,
                        name=name.lower(),
                        at=utc_dt,
                        method=method_key,
                    )
                )
                touched += 1
            elif existing.at != utc_dt or existing.method != method_key:
                existing.at = utc_dt
                existing.method = method_key
                touched += 1
    session.commit()
    logger.info("prayer cache: %d row(s) touched (%d days from %s)", touched, days, start)
    return touched


def upcoming(session: Session, *, hours: int = 24, now: datetime | None = None) -> list[PrayerTime]:
    from datetime import UTC

    now = now or datetime.now(UTC)
    end = now + timedelta(hours=hours)
    stmt = (
        select(PrayerTime)
        .where(PrayerTime.at >= now, PrayerTime.at <= end)
        .order_by(PrayerTime.at.asc())
    )
    return list(session.scalars(stmt))


def mark_prayed(session: Session, prayer_id: int, *, when: datetime | None = None) -> PrayerTime | None:
    from datetime import UTC

    p = session.get(PrayerTime, prayer_id)
    if p is None:
        return None
    p.prayed_at = when or datetime.now(UTC)
    session.commit()
    return p
