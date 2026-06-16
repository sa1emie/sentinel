"""Study-block auto-scheduler.

Algorithm (greedy, deterministic):

  1. Window = [now, now + horizon_days].
  2. Build "busy" intervals from: classes (Events of type lecture), all active
     Commitments (RRULE-expanded), PrayerTimes (if block_calendar=true), and
     existing study_blocks with status != "skipped". Apply buffer_minutes
     padding on each side.
  3. Constrain each day to [daily_window_start, daily_window_end] local.
     Optionally exclude weekends (allow_weekend=false).
  4. Slice the day into free intervals ≥ min_block_minutes. Cap any single
     interval at max_block_minutes (split if longer).
  5. Score open targets:
       - Exams (Event.event_type in {exam, quiz}) → weight = exam_weight,
         scaled by 1/days_until.
       - Assignments not done → weight = assignment_weight, scaled by 1/days_until.
       Sooner deadlines pull harder.
  6. Allocate slots round-robin across top-scoring targets, preferring blocks
     closer to (but not past) the deadline.
  7. Wipe existing planned blocks in the window first (status="planned").
     Done/skipped blocks are preserved as busy.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from sentinel.commitments.store import expand_busy_intervals
from sentinel.config import Settings, load_settings
from sentinel.db.models import Assignment, Event, PrayerTime, StudyBlock

logger = logging.getLogger(__name__)


# ---------- target enumeration ----------


@dataclass
class Target:
    kind: str  # exam|assignment
    target_id: int
    course_id: int | None
    title: str
    deadline_utc: datetime
    weight: float
    needed_minutes: int  # rough total study budget for this target


def _enumerate_targets(
    session: Session, *, now: datetime, horizon: datetime, settings: Settings
) -> list[Target]:
    out: list[Target] = []
    sb = settings.study_blocks

    # Exams within horizon (or extended exam horizon — we look 30 days for exams
    # since you need lead time for them).
    exam_horizon = now + timedelta(days=max(30, sb.horizon_days))
    for ev in session.scalars(
        select(Event).where(
            Event.event_type.in_(["exam", "quiz"]),
            Event.start_at >= now,
            Event.start_at <= exam_horizon,
        )
    ):
        days = max(1.0, (ev.start_at - now).total_seconds() / 86400.0)
        out.append(
            Target(
                kind="exam",
                target_id=ev.id,
                course_id=ev.course_id,
                title=ev.title,
                deadline_utc=ev.start_at,
                weight=sb.exam_weight / days,
                needed_minutes=sb.default_hours_per_exam * 60,
            )
        )

    # Assignments due within horizon
    for a in session.scalars(
        select(Assignment).where(
            Assignment.due_at.is_not(None),
            Assignment.due_at >= now,
            Assignment.due_at <= horizon,
            Assignment.submitted_at.is_(None),
            Assignment.completed_at.is_(None),
        )
    ):
        days = max(0.5, (a.due_at - now).total_seconds() / 86400.0)
        # Bigger assignments (by points) get a small bump.
        size_factor = 1.0 + (min(a.points_possible or 0, 200) / 200.0)
        out.append(
            Target(
                kind="assignment",
                target_id=a.id,
                course_id=a.course_id,
                title=a.title,
                deadline_utc=a.due_at,
                weight=(sb.assignment_weight * size_factor) / days,
                needed_minutes=max(60, int(min(a.points_possible or 60, 240))),
            )
        )

    out.sort(key=lambda t: t.weight, reverse=True)
    return out


# ---------- busy intervals ----------


def _busy_intervals(
    session: Session, *, window_start: datetime, window_end: datetime, settings: Settings
) -> list[tuple[datetime, datetime]]:
    busy: list[tuple[datetime, datetime]] = []

    # Classes (lectures from Canvas events)
    for ev in session.scalars(
        select(Event).where(
            Event.start_at >= window_start - timedelta(hours=4),
            Event.start_at <= window_end,
        )
    ):
        end = ev.end_at or (ev.start_at + timedelta(hours=1))
        busy.append((ev.start_at, end))

    # Commitments
    for s, e, _c in expand_busy_intervals(
        session, window_start=window_start, window_end=window_end
    ):
        busy.append((s, e))

    # Prayers (treated as 15-min blocks)
    if settings.prayer.enabled and settings.prayer.block_calendar:
        for p in session.scalars(
            select(PrayerTime).where(
                PrayerTime.at >= window_start - timedelta(minutes=15),
                PrayerTime.at <= window_end,
            )
        ):
            busy.append((p.at, p.at + timedelta(minutes=15)))

    # Existing non-skipped study blocks
    for sb in session.scalars(
        select(StudyBlock).where(
            StudyBlock.start_at >= window_start - timedelta(hours=4),
            StudyBlock.start_at <= window_end,
            StudyBlock.status != "skipped",
        )
    ):
        busy.append((sb.start_at, sb.end_at))

    # Apply buffer
    buf = timedelta(minutes=settings.study_blocks.buffer_minutes)
    padded = [(s - buf, e + buf) for s, e in busy]
    return _merge(padded)


def _merge(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    if not intervals:
        return []
    intervals = sorted(intervals)
    out = [intervals[0]]
    for s, e in intervals[1:]:
        ls, le = out[-1]
        if s <= le:
            out[-1] = (ls, max(le, e))
        else:
            out.append((s, e))
    return out


# ---------- free interval generation ----------


def _day_window_utc(day_local_date, tz: ZoneInfo, start_t: time, end_t: time) -> tuple[datetime, datetime]:
    s = datetime.combine(day_local_date, start_t).replace(tzinfo=tz).astimezone(UTC)
    e = datetime.combine(day_local_date, end_t).replace(tzinfo=tz).astimezone(UTC)
    return s, e


def _free_slots(
    *,
    window_start: datetime,
    window_end: datetime,
    busy: list[tuple[datetime, datetime]],
    settings: Settings,
) -> list[tuple[datetime, datetime]]:
    sb = settings.study_blocks
    tz = settings.timezone
    out: list[tuple[datetime, datetime]] = []
    min_dur = timedelta(minutes=sb.min_block_minutes)
    max_dur = timedelta(minutes=sb.max_block_minutes)

    cur_local_date = window_start.astimezone(tz).date()
    end_local_date = window_end.astimezone(tz).date()

    while cur_local_date <= end_local_date:
        if not sb.allow_weekend and cur_local_date.weekday() >= 5:
            cur_local_date += timedelta(days=1)
            continue
        day_s, day_e = _day_window_utc(cur_local_date, tz, sb.daily_window_start, sb.daily_window_end)
        day_s = max(day_s, window_start)
        day_e = min(day_e, window_end)
        if day_e <= day_s:
            cur_local_date += timedelta(days=1)
            continue

        # Walk busy intervals overlapping this day window
        cursor = day_s
        for bs, be in busy:
            if be <= day_s or bs >= day_e:
                continue
            if bs > cursor:
                gap_end = min(bs, day_e)
                _emit_chunked(out, cursor, gap_end, min_dur, max_dur)
            cursor = max(cursor, be)
            if cursor >= day_e:
                break
        if cursor < day_e:
            _emit_chunked(out, cursor, day_e, min_dur, max_dur)

        cur_local_date += timedelta(days=1)

    return out


def _emit_chunked(
    out: list[tuple[datetime, datetime]],
    start: datetime,
    end: datetime,
    min_dur: timedelta,
    max_dur: timedelta,
) -> None:
    cur = start
    while end - cur >= min_dur:
        chunk_end = min(cur + max_dur, end)
        # Avoid leaving a tail shorter than min_dur — extend or stop.
        remainder = end - chunk_end
        if remainder > timedelta(0) and remainder < min_dur:
            chunk_end = end
        out.append((cur, chunk_end))
        cur = chunk_end


# ---------- planning ----------


def plan(
    session: Session,
    *,
    settings: Settings | None = None,
    now: datetime | None = None,
) -> int:
    """Wipe planned blocks in the horizon, build a fresh plan. Returns count created."""
    settings = settings or load_settings()
    now = now or datetime.now(UTC)
    horizon = now + timedelta(days=settings.study_blocks.horizon_days)

    # Wipe planned-only blocks in window
    session.execute(
        delete(StudyBlock).where(
            StudyBlock.start_at >= now,
            StudyBlock.start_at <= horizon,
            StudyBlock.status == "planned",
        )
    )
    session.flush()

    targets = _enumerate_targets(session, now=now, horizon=horizon, settings=settings)
    if not targets:
        session.commit()
        return 0

    busy = _busy_intervals(session, window_start=now, window_end=horizon, settings=settings)
    slots = _free_slots(window_start=now, window_end=horizon, busy=busy, settings=settings)
    if not slots:
        session.commit()
        return 0

    # Track remaining minutes per target
    remaining = {(t.kind, t.target_id): t.needed_minutes for t in targets}
    {(t.kind, t.target_id): t for t in targets}

    created = 0
    # Iterate slots earliest-first; assign each to the highest-weight target
    # whose deadline is still in the future and that needs more minutes.
    for slot_s, slot_e in slots:
        candidates = [
            t
            for t in targets
            if remaining[(t.kind, t.target_id)] > 0 and t.deadline_utc > slot_e
        ]
        if not candidates:
            continue
        candidates.sort(key=lambda t: t.weight, reverse=True)
        chosen = candidates[0]
        slot_minutes = int((slot_e - slot_s).total_seconds() // 60)

        block = StudyBlock(
            course_id=chosen.course_id,
            target_type=chosen.kind,
            target_id=chosen.target_id,
            title=f"Study: {chosen.title[:80]}",
            start_at=slot_s,
            end_at=slot_e,
            status="planned",
            weight=chosen.weight,
        )
        session.add(block)
        remaining[(chosen.kind, chosen.target_id)] -= slot_minutes
        created += 1

    session.commit()
    logger.info(
        "study planner: %d block(s) created across %d target(s)", created, len(targets)
    )
    return created
