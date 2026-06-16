"""Reminder generation + dispatch.

Two responsibilities:

1. `generate_reminders_for_assignment(...)` — given an assignment, insert a
   reminder row per (offset, channel) combination configured in `config.yaml`,
   idempotently. The unique constraint on reminders(target_type, target_id,
   scheduled_at, channel) makes repeated calls safe.

2. `dispatch_due_reminders(...)` — called periodically by the scheduler.
   Selects reminders where scheduled_at <= now and sent_at is NULL, sends
   them via the configured channel, and updates sent_at or send_error.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from sentinel.config import Settings, load_settings
from sentinel.db.models import Assignment, Reminder
from sentinel.reminders import copy
from sentinel.reminders.channels import Channel, ChannelError
from sentinel.reminders.channels.pushover import Pushover
from sentinel.reminders.channels.telegram import Telegram
from sentinel.reminders.channels.twilio_sms import TwilioSMS

logger = logging.getLogger(__name__)


# ---------- generation ----------


def _morning_of(due_at: datetime, hour: int, tz) -> datetime:
    """7am local on the day the item is due, returned as UTC."""
    local_due = due_at.astimezone(tz)
    local_morning = local_due.replace(
        hour=hour, minute=0, second=0, microsecond=0
    )
    return local_morning.astimezone(UTC)


def _tier_for(offset_hours: int | None, morning_of: bool, settings: Settings) -> int:
    tiers = settings.reminders.tiers
    if morning_of:
        return tiers.get("morning_of", 2)
    return tiers.get(str(offset_hours), 1)


def _channels_for_tier(tier: int, settings: Settings) -> list[str]:
    return settings.channels.for_tier(tier)


def generate_reminders_for_assignment(
    session: Session,
    assignment: Assignment,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> int:
    """Insert reminders for one assignment. Returns count inserted."""
    settings = settings or load_settings()
    now = now or datetime.now(UTC)

    if assignment.due_at is None:
        return 0
    if assignment.completed_at is not None or assignment.submitted_at is not None:
        return 0

    due = assignment.due_at
    if due.tzinfo is None:
        due = due.replace(tzinfo=UTC)

    # Slots: list of (scheduled_at, tier, offset_hours, is_morning_of)
    slots: list[tuple[datetime, int, int | None, bool]] = []
    for offset in settings.reminders.offsets_hours:
        at = due - timedelta(hours=offset)
        tier = _tier_for(offset, False, settings)
        slots.append((at, tier, offset, False))

    morning_at = _morning_of(due, settings.reminders.morning_of_hour, settings.timezone)
    if morning_at < due:
        slots.append((morning_at, _tier_for(None, True, settings), None, True))

    inserted = 0
    course_code = assignment.course.code if assignment.course else "?"
    for scheduled_at, tier, offset, is_morning in slots:
        if scheduled_at <= now:
            continue  # past — don't schedule reminders we already missed
        for channel in _channels_for_tier(tier, settings):
            ack_code = copy.generate_ack_code(settings.reminders.ack_code_length)
            message = copy.render(
                tier=tier,
                offset_hours=offset,
                is_morning_of=is_morning,
                course_code=course_code,
                title=assignment.title,
                due_at=due,
                ack_code=ack_code,
                tz=settings.timezone,
                now=now,
            )
            rem = Reminder(
                target_type="assignment",
                target_id=assignment.id,
                scheduled_at=scheduled_at,
                channel=channel,
                tier=tier,
                message=message,
                ack_code=ack_code,
            )
            session.add(rem)
            try:
                session.flush()
                inserted += 1
            except IntegrityError:
                # Already scheduled for this (target, slot, channel). Safe.
                session.rollback()
    return inserted


def generate_for_all_pending_assignments(
    session: Session, *, settings: Settings | None = None
) -> int:
    settings = settings or load_settings()
    stmt = select(Assignment).where(
        Assignment.due_at.is_not(None),
        Assignment.completed_at.is_(None),
        Assignment.submitted_at.is_(None),
    )
    total = 0
    for a in session.scalars(stmt):
        total += generate_reminders_for_assignment(session, a, settings=settings)
    session.commit()
    return total


# ---------- dispatch ----------

ChannelFactory = Callable[[], Channel]


def _default_channel_factories(dry_run: bool) -> dict[str, ChannelFactory]:
    return {
        "twilio": lambda: TwilioSMS(dry_run=dry_run),
        "pushover": lambda: Pushover(dry_run=dry_run),
        "telegram": lambda: Telegram(dry_run=dry_run),
    }


def _in_quiet_hours(now_local: time, settings: Settings) -> bool:
    return settings.quiet_hours.contains(now_local)


def dispatch_due_reminders(
    session: Session,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
    channels: dict[str, Channel] | None = None,
) -> dict[str, int]:
    """Send all reminders whose scheduled_at <= now and not yet sent.

    Returns counts: {"sent": N, "skipped_quiet": N, "errored": N}.
    """
    settings = settings or load_settings()
    now = now or datetime.now(UTC)
    now_local = now.astimezone(settings.timezone).time()

    resolved: dict[str, Channel] = dict(channels) if channels else {}
    factories = _default_channel_factories(settings.dry_run)

    sent = 0
    skipped_quiet = 0
    errored = 0

    stmt = (
        select(Reminder)
        .where(Reminder.scheduled_at <= now, Reminder.sent_at.is_(None))
        .order_by(Reminder.scheduled_at.asc())
    )
    for r in session.scalars(stmt):
        # Quiet hours gate: SMS only, and only when Pushover priority wouldn't
        # bypass (tier 1 & 2 skip; tier 3 still fires because it's urgent).
        if r.channel == "twilio" and r.tier < 3 and _in_quiet_hours(now_local, settings):
            skipped_quiet += 1
            continue

        if r.channel not in resolved:
            factory = factories.get(r.channel)
            if factory is None:
                logger.warning("No factory for channel %r; skipping reminder %d", r.channel, r.id)
                errored += 1
                continue
            try:
                resolved[r.channel] = factory()
            except Exception as e:  # env missing, provider init failure
                logger.error("channel %s init failed: %s", r.channel, e)
                r.send_error = f"channel init failed: {e}"
                errored += 1
                session.flush()
                continue

        priority = 1 if r.tier >= 3 else 0
        try:
            receipt = resolved[r.channel].send(message=r.message, priority=priority)
            r.sent_at = datetime.now(UTC)
            r.send_error = None
            logger.info("sent reminder id=%d channel=%s receipt=%s", r.id, r.channel, receipt)
            sent += 1
        except ChannelError as e:
            r.send_error = str(e)
            errored += 1
            logger.error("reminder id=%d send failed: %s", r.id, e)

        session.flush()

    session.commit()
    return {"sent": sent, "skipped_quiet": skipped_quiet, "errored": errored}


def acknowledge(
    session: Session,
    reminder_id: int,
    *,
    method: str = "cli",
    now: datetime | None = None,
) -> Reminder | None:
    """Mark a reminder acked and write the ack_log entry."""
    from sentinel.db.models import AckLog

    now = now or datetime.now(UTC)
    r = session.get(Reminder, reminder_id)
    if r is None:
        return None
    if r.acked_at is None:
        r.acked_at = now
        r.ack_method = method
        session.add(AckLog(reminder_id=r.id, acked_at=now, method=method))
        if r.target_type == "prayer":
            from sentinel.db.models import PrayerTime

            p = session.get(PrayerTime, r.target_id)
            if p is not None and p.prayed_at is None:
                p.prayed_at = now
        session.commit()
    return r


def find_unacked_by_code(session: Session, code: str) -> Reminder | None:
    """Locate the most recent unacked reminder with the given ack code."""
    stmt = (
        select(Reminder)
        .where(Reminder.ack_code == code.upper(), Reminder.acked_at.is_(None))
        .order_by(Reminder.scheduled_at.desc())
    )
    return session.scalars(stmt).first()


def pending_reminders(session: Session, target_type: str, target_id: int) -> Iterable[Reminder]:
    stmt = select(Reminder).where(
        Reminder.target_type == target_type,
        Reminder.target_id == target_id,
        Reminder.acked_at.is_(None),
    )
    return session.scalars(stmt).all()
