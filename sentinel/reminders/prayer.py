"""Prayer reminders: before / at / after each prayer.

before: tier 1, "Maghrib in 15min."
at:     tier 2, "Maghrib now. Stop what you're doing."
after:  tier 2, "Did you pray Maghrib? Reply ACK <code> if you did."

The 'after' slot is the accountability ping. Acking it sets prayed_at on the
PrayerTime row (handled by the ack flow in engine.acknowledge → check
target_type="prayer" hook).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sentinel.config import Settings, load_settings
from sentinel.db.models import PrayerTime, Reminder
from sentinel.reminders import copy

logger = logging.getLogger(__name__)


def _channels_for_tier(tier: int, settings: Settings) -> list[str]:
    return settings.channels.for_tier(tier)


def _render(slot: str, name: str, at_local_str: str) -> str:
    n = name.capitalize()
    if slot == "before":
        return f"{n} in 15 min ({at_local_str})."
    if slot == "at":
        return f"{n} now ({at_local_str}). Stop what you're doing."
    return f"Did you pray {n}? It was at {at_local_str}. Reply ACK"


def generate_for_prayer(
    session: Session,
    prayer: PrayerTime,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> int:
    settings = settings or load_settings()
    now = now or datetime.now(UTC)
    if not settings.prayer.enabled:
        return 0

    tz = settings.timezone
    at_local = prayer.at.astimezone(tz).strftime("%-I:%M%p").lower()

    slots = [
        ("before", prayer.at - timedelta(minutes=settings.prayer.before_minutes), 1),
        ("at", prayer.at, 2),
        ("after", prayer.at + timedelta(minutes=settings.prayer.after_minutes), 2),
    ]

    inserted = 0
    for slot, sched, tier in slots:
        if sched <= now:
            continue
        if prayer.prayed_at is not None and slot == "after":
            continue  # already prayed; don't ask
        for channel in _channels_for_tier(tier, settings):
            ack_code = copy.generate_ack_code(settings.reminders.ack_code_length)
            base = _render(slot, prayer.name, at_local)
            message = (
                f"{base} {ack_code} to confirm." if slot == "after"
                else f"{base} Reply ACK {ack_code} to dismiss."
            )
            r = Reminder(
                target_type="prayer",
                target_id=prayer.id,
                scheduled_at=sched,
                channel=channel,
                tier=tier,
                message=message,
                ack_code=ack_code,
            )
            session.add(r)
            try:
                session.flush()
                inserted += 1
            except IntegrityError:
                session.rollback()
    return inserted


def generate_for_all_upcoming(
    session: Session, *, settings: Settings | None = None, hours: int = 48
) -> int:
    settings = settings or load_settings()
    now = datetime.now(UTC)
    horizon = now + timedelta(hours=hours)
    stmt = (
        select(PrayerTime)
        .where(PrayerTime.at >= now, PrayerTime.at <= horizon)
        .order_by(PrayerTime.at.asc())
    )
    total = 0
    for p in session.scalars(stmt):
        total += generate_for_prayer(session, p, settings=settings, now=now)
    session.commit()
    return total
