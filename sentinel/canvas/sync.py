"""Canvas LMS sync — idempotent pull of courses, assignments, events.

Upserts by Canvas IDs. Writes a `sync_log` row for each run so the self-monitor
job can detect stale syncs. The canvasapi library is wrapped behind a thin
factory so tests can substitute a fake client.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.config import Settings, load_settings, require_env
from sentinel.db.models import Assignment, Course, Event, SyncLog

logger = logging.getLogger(__name__)


class CanvasClientProto(Protocol):
    def get_courses(self, **kwargs: Any) -> Iterable[Any]: ...


def _build_client() -> CanvasClientProto:
    env = require_env("CANVAS_API_URL", "CANVAS_API_TOKEN")
    from canvasapi import Canvas

    return Canvas(env["CANVAS_API_URL"], env["CANVAS_API_TOKEN"])


def _to_utc(value: Any) -> datetime | None:
    """Canvas returns ISO8601 strings; canvasapi sometimes parses to datetime.
    Normalize to UTC-aware datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, str):
        # Canvas uses "2026-05-15T23:59:00Z" — fromisoformat handles "+00:00", not "Z".
        s = value.replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            return None
        return dt.astimezone(UTC)
    return None


def _getattr(obj: Any, name: str, default: Any = None) -> Any:
    """canvasapi objects are attribute-style. Falls back to dict-style access."""
    v = getattr(obj, name, None)
    if v is None and isinstance(obj, dict):
        v = obj.get(name, default)
    return v if v is not None else default


# ---------- run tracking ----------


@dataclass
class SyncCounts:
    added: int = 0
    updated: int = 0


@contextmanager
def _run(session: Session, source: str) -> Iterator[SyncLog]:
    run = SyncLog(
        source=source, started_at=datetime.now(UTC), status="running"
    )
    session.add(run)
    session.flush()
    try:
        yield run
        run.status = "success"
        run.finished_at = datetime.now(UTC)
        session.commit()
    except Exception as e:
        run.status = "error"
        run.error_message = str(e)
        run.finished_at = datetime.now(UTC)
        session.commit()
        raise


# ---------- upsert helpers ----------


def _upsert_course(session: Session, raw: Any, counts: SyncCounts) -> Course | None:
    canvas_id = _getattr(raw, "id")
    if canvas_id is None:
        return None
    end_at = _to_utc(_getattr(raw, "end_at"))
    code = _getattr(raw, "course_code") or _getattr(raw, "name") or f"canvas-{canvas_id}"
    name = _getattr(raw, "name") or code

    existing = session.scalar(select(Course).where(Course.canvas_course_id == canvas_id))
    if existing is None:
        course = Course(
            code=str(code)[:32],
            name=str(name)[:255],
            term=str(_getattr(raw, "term", {}).get("name")) if _getattr(raw, "term") else None,
            term_end_at=end_at,
            canvas_course_id=canvas_id,
        )
        session.add(course)
        session.flush()
        counts.added += 1
        return course

    dirty = False
    if existing.name != name:
        existing.name = str(name)[:255]
        dirty = True
    if existing.term_end_at != end_at:
        existing.term_end_at = end_at
        dirty = True
    if dirty:
        counts.updated += 1
    return existing


def _upsert_assignment(
    session: Session, course: Course, raw: Any, counts: SyncCounts
) -> None:
    canvas_id = _getattr(raw, "id")
    if canvas_id is None:
        return
    due_at = _to_utc(_getattr(raw, "due_at"))
    title = _getattr(raw, "name") or f"canvas-assignment-{canvas_id}"
    description = _getattr(raw, "description")
    points = _getattr(raw, "points_possible")
    url = _getattr(raw, "html_url")

    existing = session.scalar(select(Assignment).where(Assignment.canvas_id == canvas_id))
    if existing is None:
        session.add(
            Assignment(
                course_id=course.id,
                title=str(title)[:512],
                description=description,
                due_at=due_at,
                source="canvas",
                canvas_id=canvas_id,
                points_possible=float(points) if points is not None else None,
                url=url,
            )
        )
        counts.added += 1
        return

    dirty = False
    if existing.title != title:
        existing.title = str(title)[:512]
        dirty = True
    if existing.due_at != due_at:
        existing.due_at = due_at
        dirty = True
    if existing.description != description:
        existing.description = description
        dirty = True
    if existing.url != url:
        existing.url = url
        dirty = True
    if dirty:
        counts.updated += 1


def _upsert_event(
    session: Session, course: Course, raw: Any, counts: SyncCounts
) -> None:
    canvas_id = _getattr(raw, "id")
    if canvas_id is None:
        return
    start_at = _to_utc(_getattr(raw, "start_at"))
    if start_at is None:
        return  # calendar events without a start time are useless here
    end_at = _to_utc(_getattr(raw, "end_at"))
    title = _getattr(raw, "title") or f"canvas-event-{canvas_id}"
    location = _getattr(raw, "location_name")
    event_type = _classify_event(str(title))

    existing = session.scalar(select(Event).where(Event.canvas_id == canvas_id))
    if existing is None:
        session.add(
            Event(
                course_id=course.id,
                title=str(title)[:512],
                event_type=event_type,
                start_at=start_at,
                end_at=end_at,
                location=location,
                source="canvas",
                canvas_id=canvas_id,
            )
        )
        counts.added += 1
        return

    dirty = False
    if existing.title != title:
        existing.title = str(title)[:512]
        dirty = True
    if existing.start_at != start_at:
        existing.start_at = start_at
        dirty = True
    if existing.end_at != end_at:
        existing.end_at = end_at
        dirty = True
    if existing.location != location:
        existing.location = location
        dirty = True
    if dirty:
        counts.updated += 1


def _classify_event(title: str) -> str:
    t = title.lower()
    if "exam" in t or "midterm" in t or "final" in t:
        return "exam"
    if "quiz" in t:
        return "quiz"
    if "lecture" in t or "class" in t:
        return "lecture"
    if "reading" in t:
        return "reading"
    return "other"


# ---------- main entrypoint ----------


def sync_all(
    session: Session,
    *,
    settings: Settings | None = None,
    client_factory: Callable[[], CanvasClientProto] = _build_client,
    now: datetime | None = None,
) -> SyncCounts:
    """Run the full Canvas sync. Returns cumulative add/update counts."""
    settings = settings or load_settings()
    now = now or datetime.now(UTC)
    counts = SyncCounts()

    client = client_factory()
    with _run(session, source="canvas") as log:
        courses_raw = list(client.get_courses(enrollment_state="active", include=["term"]))

        for raw in courses_raw:
            end_at = _to_utc(_getattr(raw, "end_at"))
            if settings.canvas.term_scope == "future-only":
                if end_at is not None and end_at < now:
                    continue

            course = _upsert_course(session, raw, counts)
            if course is None:
                continue

            # Assignments
            try:
                for a in raw.get_assignments():
                    _upsert_assignment(session, course, a, counts)
            except Exception as e:
                logger.warning("assignments fetch failed for %s: %s", course.code, e)

            # Calendar events live on the top-level Canvas client, not courses.
            get_events = getattr(client, "get_calendar_events", None)
            if callable(get_events):
                try:
                    events = get_events(
                        context_codes=[f"course_{course.canvas_course_id}"],
                        all_events=True,
                    )
                    for ev in events:
                        _upsert_event(session, course, ev, counts)
                except Exception as e:
                    logger.warning("events fetch failed for %s: %s", course.code, e)

        session.flush()
        log.items_added = counts.added
        log.items_updated = counts.updated
    return counts


def last_success(session: Session) -> SyncLog | None:
    stmt = (
        select(SyncLog)
        .where(SyncLog.source == "canvas", SyncLog.status == "success")
        .order_by(SyncLog.finished_at.desc())
    )
    return session.scalars(stmt).first()
