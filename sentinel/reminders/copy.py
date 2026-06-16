"""Reminder message templates + ack-code generator.

Tone: blunt, factual, no niceties. Copy references the target by course code
and title so you can tell at a glance what's overdue. Templates per tier.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

# Excludes 0 / O / 1 / I / L because they are ambiguous in SMS when replying
# with an ack code. 31 chars => 31**3 = 29,791 combinations for a 3-char code.
ACK_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"


def generate_ack_code(length: int = 3) -> str:
    return "".join(secrets.choice(ACK_ALPHABET) for _ in range(length))


def _humanize_delta(due: datetime, now: datetime) -> str:
    """'in 3h', 'in 2d', 'now', 'overdue 1h'."""
    delta = due - now
    secs = int(delta.total_seconds())
    if secs < -60:
        mins = abs(secs) // 60
        if mins < 60:
            return f"overdue {mins}m"
        hours = mins // 60
        if hours < 48:
            return f"overdue {hours}h"
        return f"overdue {hours // 24}d"
    if secs < 60:
        return "now"
    mins = secs // 60
    if mins < 60:
        return f"in {mins}m"
    hours = mins // 60
    if hours < 48:
        return f"in {hours}h"
    return f"in {hours // 24}d"


def _local_time(dt: datetime, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).strftime("%-I:%M%p").lower()


def render(
    *,
    tier: int,
    offset_hours: int | None,
    is_morning_of: bool,
    course_code: str,
    title: str,
    due_at: datetime,
    ack_code: str,
    tz: ZoneInfo,
    now: datetime | None = None,
) -> str:
    """Render one reminder message.

    offset_hours is None when this is the morning-of slot (is_morning_of=True),
    otherwise it is the configured hours-before-due offset.
    """
    now = now or datetime.now(UTC)
    when = _humanize_delta(due_at, now)
    local = _local_time(due_at, tz)

    header = f"{course_code} — {title}"
    footer = f"Reply ACK {ack_code} to dismiss."

    if tier == 1:
        body = f"due {when} ({local})."
    elif tier == 2:
        if is_morning_of:
            body = f"DUE TODAY {local}. Start it now."
        else:
            body = f"due {when} ({local}). Start it."
    else:  # tier 3
        body = f"due {when} ({local}). You haven't finished. Stop scrolling."

    return f"{header}: {body} {footer}"


def render_health_alert(stale_hours: int, last_success: datetime | None, tz: ZoneInfo) -> str:
    if last_success is None:
        last = "never"
    else:
        last = last_success.astimezone(tz).strftime("%Y-%m-%d %H:%M")
    return (
        f"SENTINEL: Canvas sync last succeeded {last} "
        f"({stale_hours}h stale). Something's broken. Check logs."
    )
