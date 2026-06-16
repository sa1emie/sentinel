"""Commitment CRUD + RRULE expansion.

Commitments are fixed time obligations: classes, work shifts, prayers,
appointments. The study scheduler treats them as immovable busy intervals.

For recurring entries we store an RRULE string (RFC 5545 syntax minus the
"RRULE:" prefix) plus a base dtstart and duration. `expand_busy_intervals`
expands all active commitments into concrete (start_utc, end_utc) tuples
within a window.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from dateutil import rrule as _rr
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.db.models import Commitment

VALID_KINDS = {"class", "work", "prayer", "other"}


def add(
    session: Session,
    *,
    title: str,
    kind: str,
    dtstart_local: datetime,
    duration_minutes: int,
    tz: ZoneInfo,
    rrule: str | None = None,
    location: str | None = None,
    notes: str | None = None,
) -> Commitment:
    if kind not in VALID_KINDS:
        raise ValueError(f"kind must be one of {VALID_KINDS}, got {kind!r}")
    if dtstart_local.tzinfo is None:
        dtstart_local = dtstart_local.replace(tzinfo=tz)
    c = Commitment(
        title=title,
        kind=kind,
        dtstart=dtstart_local.astimezone(UTC),
        duration_minutes=duration_minutes,
        rrule=rrule,
        location=location,
        notes=notes,
        active=True,
    )
    session.add(c)
    session.commit()
    return c


def remove(session: Session, commitment_id: int) -> bool:
    c = session.get(Commitment, commitment_id)
    if c is None:
        return False
    session.delete(c)
    session.commit()
    return True


def deactivate(session: Session, commitment_id: int) -> bool:
    c = session.get(Commitment, commitment_id)
    if c is None:
        return False
    c.active = False
    session.commit()
    return True


def list_all(session: Session, *, active_only: bool = True) -> list[Commitment]:
    stmt = select(Commitment).order_by(Commitment.dtstart.asc())
    if active_only:
        stmt = stmt.where(Commitment.active.is_(True))
    return list(session.scalars(stmt))


def expand_one(
    c: Commitment, *, window_start: datetime, window_end: datetime
) -> list[tuple[datetime, datetime]]:
    """Yield (start_utc, end_utc) instances of `c` overlapping the window."""
    duration = timedelta(minutes=c.duration_minutes)
    if not c.rrule:
        end = c.dtstart + duration
        if end > window_start and c.dtstart < window_end:
            return [(c.dtstart, end)]
        return []

    # rrulestr requires "DTSTART:..." or a separate dtstart kwarg.
    rule = _rr.rrulestr(c.rrule, dtstart=c.dtstart)
    out: list[tuple[datetime, datetime]] = []
    # rrule.between returns occurrences strictly inside [after, before];
    # add some slack so a recurrence starting *before* window_start but ending
    # inside it is still captured.
    after = window_start - duration - timedelta(seconds=1)
    for occ in rule.between(after, window_end, inc=True):
        if occ.tzinfo is None:
            occ = occ.replace(tzinfo=UTC)
        end = occ + duration
        if end > window_start and occ < window_end:
            out.append((occ, end))
    return out


def expand_busy_intervals(
    session: Session,
    *,
    window_start: datetime,
    window_end: datetime,
) -> list[tuple[datetime, datetime, Commitment]]:
    """All active commitments expanded to (start, end, commitment) within the window."""
    out: list[tuple[datetime, datetime, Commitment]] = []
    for c in list_all(session, active_only=True):
        for s, e in expand_one(c, window_start=window_start, window_end=window_end):
            out.append((s, e, c))
    out.sort(key=lambda t: t[0])
    return out
