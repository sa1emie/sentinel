"""JSON API for the Sentinel dashboard frontend.

Exposes one big `/api/dashboard` bundle that matches the shape the React
mockup's `data.jsx` produces, plus action endpoints (ack, prayed, done, skip,
force sync). Field names are kept consistent with data.jsx so the frontend
swap is minimal.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from sentinel.canvas import sync as canvas_sync
from sentinel.commitments.store import expand_busy_intervals
from sentinel.config import load_settings
from sentinel.db.models import (
    Assignment,
    Commitment,
    Course,
    Event,
    ParseLog,
    PrayerTime,
    Reminder,
    StudyBlock,
)
from sentinel.db.session import session_scope
from sentinel.reminders import engine as reminder_engine
from sentinel.timeutil import end_of_local_day, start_of_local_day

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["dashboard"])


# ---------- formatting helpers ----------


def _local_time_str(dt: datetime, tz: ZoneInfo, with_day: bool = False) -> str:
    local = dt.astimezone(tz)
    s = local.strftime("%-I:%M%p").lower()
    if with_day:
        s = f"{s} {local.strftime('%a')}"
    return s


def _local_minute_of_day(dt: datetime, tz: ZoneInfo) -> int:
    local = dt.astimezone(tz)
    return local.hour * 60 + local.minute


def _day_offset(dt: datetime, today_local_date, tz: ZoneInfo) -> int:
    return (dt.astimezone(tz).date() - today_local_date).days


def _color_for_assignment(due_at: datetime, now: datetime, overdue: bool) -> str:
    if overdue:
        return "red"
    delta = (due_at - now).total_seconds() / 3600
    if delta <= 24:
        return "amber"
    return "cyan"


# ---------- serializers ----------


def _serialize_assignment(a: Assignment, *, now: datetime, tz: ZoneInfo, today_date) -> dict:
    overdue = a.due_at is not None and a.due_at < now and a.submitted_at is None and a.completed_at is None
    submitted = a.submitted_at is not None or a.completed_at is not None
    return {
        "id": a.id,
        "course_code": a.course.code if a.course else "?",
        "title": a.title,
        "due_at": a.due_at.isoformat() if a.due_at else None,
        "due_at_local": _local_time_str(a.due_at, tz, with_day=True) if a.due_at else None,
        "points_possible": a.points_possible,
        "color_token": _color_for_assignment(a.due_at, now, overdue) if a.due_at else "cyan",
        "submitted": submitted,
        "overdue": overdue,
        "source": a.source,
        "url": a.url or "#",
        "day_offset": _day_offset(a.due_at, today_date, tz) if a.due_at else 0,
    }


def _serialize_prayer(p: PrayerTime, *, now: datetime, tz: ZoneInfo, next_id: int | None) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "date_local": p.date_local.isoformat(),
        "at": p.at.isoformat(),
        "at_local": _local_time_str(p.at, tz),
        "minute": _local_minute_of_day(p.at, tz),
        "prayed": p.prayed_at is not None,
        "is_next": p.id == next_id,
    }


def _serialize_study(b: StudyBlock, *, tz: ZoneInfo, today_date) -> dict:
    minutes = int((b.end_at - b.start_at).total_seconds() // 60)
    course_code = "—"
    if b.course_id:
        # course is not back-populated on StudyBlock; fetch lazily upstream.
        # We resolve via passed-in map for efficiency.
        pass
    return {
        "id": b.id,
        "title": b.title,
        "course_code": course_code,
        "target_type": b.target_type or "generic",
        "target_id": b.target_id,
        "start_minute": _local_minute_of_day(b.start_at, tz),
        "end_minute": _local_minute_of_day(b.end_at, tz),
        "minutes": minutes,
        "start_at_local": _local_time_str(b.start_at, tz),
        "end_at_local": _local_time_str(b.end_at, tz),
        "status": b.status,
        "color_token": "cyan",
        "day_offset": _day_offset(b.start_at, today_date, tz),
    }


def _serialize_today_event(ev: Event, *, tz: ZoneInfo) -> dict:
    end = ev.end_at or (ev.start_at + timedelta(hours=1))
    return {
        "id": ev.id,
        "course_code": ev.course.code if ev.course else "—",
        "title": ev.title,
        "event_type": "commitment" if ev.event_type == "lecture" else ev.event_type,
        "start_minute": _local_minute_of_day(ev.start_at, tz),
        "end_minute": _local_minute_of_day(end, tz),
        "start_at_local": _local_time_str(ev.start_at, tz),
        "end_at_local": _local_time_str(end, tz),
        "location": ev.location,
        "color_token": "amber",
    }


def _serialize_commitment_instance(c: Commitment, start: datetime, end: datetime, *, tz: ZoneInfo) -> dict:
    return {
        "id": c.id * 1000 + int(start.timestamp()) % 1000,  # stable-ish synthetic id
        "course_code": c.kind.upper(),
        "title": c.title,
        "event_type": "commitment",
        "start_minute": _local_minute_of_day(start, tz),
        "end_minute": _local_minute_of_day(end, tz),
        "start_at_local": _local_time_str(start, tz),
        "end_at_local": _local_time_str(end, tz),
        "location": c.location,
        "color_token": "amber",
    }


def _serialize_exam(ev: Event, *, now: datetime, tz: ZoneInfo) -> dict:
    days = max(0, int((ev.start_at - now).total_seconds() // 86400))
    return {
        "id": ev.id,
        "course_code": ev.course.code if ev.course else "—",
        "title": ev.title,
        "event_type": ev.event_type,
        "start_at": ev.start_at.isoformat(),
        "start_at_local": ev.start_at.astimezone(tz).strftime("%a %-I:%M%p").replace("AM", "am").replace("PM", "pm"),
        "location": ev.location,
        "days_until": days,
        "color_token": "purple",
    }


def _serialize_reminder(r: Reminder) -> dict:
    return {
        "id": r.id,
        "ack_code": r.ack_code,
        "tier": r.tier,
        "scheduled_at": r.scheduled_at.isoformat(),
        "channel": r.channel,
        "target_type": r.target_type,
        "target_id": r.target_id,
        "message": r.message,
        "sent": r.sent_at is not None,
        "acked": r.acked_at is not None,
    }


# ---------- dashboard bundle ----------


@router.get("/dashboard")
def dashboard() -> dict[str, Any]:
    settings = load_settings()
    tz = settings.timezone
    now = datetime.now(UTC)
    today_local = now.astimezone(tz)
    today_date = today_local.date()
    horizon_7d = now + timedelta(days=7)
    horizon_30d = now + timedelta(days=30)

    with session_scope() as s:
        # Assignments — next 7 days, not done
        a_rows = list(
            s.scalars(
                select(Assignment).where(
                    Assignment.due_at.is_not(None),
                    Assignment.due_at >= start_of_local_day(today_local, tz),
                    Assignment.due_at <= horizon_7d,
                    Assignment.submitted_at.is_(None),
                    Assignment.completed_at.is_(None),
                )
                .order_by(Assignment.due_at.asc())
            )
        )
        assignments = [_serialize_assignment(a, now=now, tz=tz, today_date=today_date) for a in a_rows]

        # Prayers — today
        p_rows = list(
            s.scalars(
                select(PrayerTime)
                .where(PrayerTime.date_local == today_date)
                .order_by(PrayerTime.at.asc())
            )
        )
        next_p = next((p for p in p_rows if p.at > now and p.prayed_at is None), None)
        prayers = [_serialize_prayer(p, now=now, tz=tz, next_id=next_p.id if next_p else None) for p in p_rows]

        # Study blocks — today + tomorrow
        eod_tomorrow = start_of_local_day(today_local + timedelta(days=2), tz)
        sb_rows = list(
            s.scalars(
                select(StudyBlock)
                .where(StudyBlock.start_at <= eod_tomorrow)
                .where(StudyBlock.end_at >= start_of_local_day(today_local, tz))
                .order_by(StudyBlock.start_at.asc())
            )
        )
        # Resolve course codes for study blocks
        course_map = {c.id: c.code for c in s.scalars(select(Course))}
        study_blocks = []
        for b in sb_rows:
            d = _serialize_study(b, tz=tz, today_date=today_date)
            d["course_code"] = course_map.get(b.course_id, "—") if b.course_id else "—"
            study_blocks.append(d)

        # Today events: classes (lectures) + commitments expanded for today
        sod = start_of_local_day(today_local, tz)
        eod = end_of_local_day(today_local, tz)
        today_events: list[dict] = []
        for ev in s.scalars(
            select(Event)
            .where(Event.start_at >= sod, Event.start_at <= eod)
            .where(Event.event_type.notin_(["exam", "quiz"]))
            .order_by(Event.start_at.asc())
        ):
            today_events.append(_serialize_today_event(ev, tz=tz))
        for cs, ce, c in expand_busy_intervals(s, window_start=sod, window_end=eod):
            today_events.append(_serialize_commitment_instance(c, cs, ce, tz=tz))

        # Exams — next 30 days
        exam_rows = list(
            s.scalars(
                select(Event)
                .where(
                    Event.event_type.in_(["exam", "quiz"]),
                    Event.start_at >= now,
                    Event.start_at <= horizon_30d,
                )
                .order_by(Event.start_at.asc())
            )
        )
        exams = [_serialize_exam(ev, now=now, tz=tz) for ev in exam_rows]

        # Reminders — pending or recently sent (last 24h)
        rem_rows = list(
            s.scalars(
                select(Reminder)
                .where(
                    (Reminder.sent_at.is_(None) & (Reminder.scheduled_at <= now + timedelta(hours=12)))
                    | (Reminder.sent_at.is_not(None) & (Reminder.acked_at.is_(None)))
                )
                .order_by(Reminder.scheduled_at.asc())
                .limit(20)
            )
        )
        reminders = [_serialize_reminder(r) for r in rem_rows]

        # Sys telemetry
        last_sync = canvas_sync.last_success(s)
        canvas_age_min = None
        canvas_last_str = None
        if last_sync and last_sync.finished_at:
            canvas_age_min = int((now - last_sync.finished_at).total_seconds() // 60)
            canvas_last_str = last_sync.finished_at.astimezone(tz).strftime("%H:%M:%S")
        prayer_age_h = None
        prayer_last_str = None
        if p_rows:
            most_recent_at = max(p.at for p in p_rows)
            prayer_age_h = max(0, int((now - most_recent_at).total_seconds() // 3600))
            prayer_last_str = most_recent_at.astimezone(tz).strftime("%H:%M:%S")
        parse_conflicts = (
            s.query(ParseLog).filter(ParseLog.kind == "conflict").count()
        )

        sys_block = {
            "canvas_last_sync": canvas_last_str,
            "canvas_age_min": canvas_age_min,
            "prayer_cache_refresh": prayer_last_str,
            "prayer_cache_age_h": prayer_age_h,
            "parse_log_conflicts": parse_conflicts,
            "reminders_pending": sum(1 for r in reminders if not r["acked"]),
            "uptime": None,  # filled in by caller if available
        }

    # Build merged today timeline for the left column
    timeline: list[dict] = []
    for e in today_events:
        timeline.append({
            "kind": "event",
            "minute": e["start_minute"],
            "end_minute": e["end_minute"],
            **e,
        })
    for p in prayers:
        timeline.append({
            "kind": "prayer",
            "minute": p["minute"],
            "end_minute": p["minute"] + 5,
            "color_token": "green",
            **p,
        })
    for b in study_blocks:
        if b["day_offset"] == 0:
            timeline.append({
                "kind": "study",
                "minute": b["start_minute"],
                "end_minute": b["end_minute"],
                **b,
            })
    for a in assignments:
        if a["day_offset"] == 0 and a["due_at"]:
            due_dt = datetime.fromisoformat(a["due_at"].replace("Z", "+00:00")).astimezone(tz)
            mn = due_dt.hour * 60 + due_dt.minute
            timeline.append({
                "kind": "due",
                "minute": mn,
                "end_minute": mn + 5,
                **a,
            })
    timeline.sort(key=lambda x: x["minute"])

    return {
        "tz": str(tz),
        "now": now.isoformat(),
        "now_minutes": _local_minute_of_day(now, tz),
        "today_date_local": today_date.isoformat(),
        "today_label": today_local.strftime("%a %b %-d"),
        "assignments": assignments,
        "prayers": prayers,
        "study_blocks": study_blocks,
        "today_events": today_events,
        "exams": exams,
        "reminders": reminders,
        "sys": sys_block,
        "timeline": timeline,
    }


# ---------- actions ----------


@router.post("/assignments/{assignment_id}/complete")
def complete_assignment(assignment_id: int) -> dict:
    """Mark an assignment completed + ack any of its pending reminders.

    Triggered by the dashboard's per-deadline ACK button.
    """
    with session_scope() as s:
        a = s.get(Assignment, assignment_id)
        if a is None:
            raise HTTPException(404, "assignment not found")
        a.completed_at = datetime.now(UTC)
        for r in s.scalars(
            select(Reminder).where(
                Reminder.target_type == "assignment",
                Reminder.target_id == assignment_id,
                Reminder.acked_at.is_(None),
            )
        ):
            reminder_engine.acknowledge(s, r.id, method="dashboard")
        return {"ok": True, "id": a.id, "completed_at": a.completed_at.isoformat()}


@router.post("/assignments/{assignment_id}/uncomplete")
def uncomplete_assignment(assignment_id: int) -> dict:
    with session_scope() as s:
        a = s.get(Assignment, assignment_id)
        if a is None:
            raise HTTPException(404, "assignment not found")
        a.completed_at = None
        s.commit()
        return {"ok": True, "id": a.id}


@router.post("/ack/{reminder_id}")
def ack_reminder(reminder_id: int) -> dict:
    with session_scope() as s:
        r = reminder_engine.acknowledge(s, reminder_id, method="dashboard")
        if r is None:
            raise HTTPException(404, "reminder not found")
        return {"ok": True, "id": r.id, "ack_code": r.ack_code}


@router.post("/prayers/{prayer_id}/prayed")
def mark_prayed(prayer_id: int, prayed: bool = True) -> dict:
    with session_scope() as s:
        p = s.get(PrayerTime, prayer_id)
        if p is None:
            raise HTTPException(404, "prayer not found")
        p.prayed_at = datetime.now(UTC) if prayed else None
        s.commit()
        return {"ok": True, "id": p.id, "prayed": prayed}


@router.post("/study/{block_id}/done")
def study_done(block_id: int) -> dict:
    return _set_study_status(block_id, "done")


@router.post("/study/{block_id}/skip")
def study_skip(block_id: int) -> dict:
    return _set_study_status(block_id, "skipped")


@router.post("/study/{block_id}/reset")
def study_reset(block_id: int) -> dict:
    return _set_study_status(block_id, "planned")


def _set_study_status(block_id: int, status: str) -> dict:
    with session_scope() as s:
        b = s.get(StudyBlock, block_id)
        if b is None:
            raise HTTPException(404, "block not found")
        b.status = status
        s.commit()
        return {"ok": True, "id": b.id, "status": status}


@router.post("/sync/canvas")
def force_canvas_sync() -> dict:
    """Run a Canvas sync immediately. Blocks until done; might take a few seconds."""
    try:
        with session_scope() as s:
            counts = canvas_sync.sync_all(s)
        with session_scope() as s:
            n = reminder_engine.generate_for_all_pending_assignments(s)
        return {"ok": True, "added": counts.added, "updated": counts.updated, "reminders_added": n}
    except Exception as e:
        logger.exception("force sync failed")
        raise HTTPException(500, str(e)) from e
