"""Canvas sync: idempotent upsert, future-only filtering, sync_log tracking."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sentinel.canvas import sync as canvas_sync
from sentinel.config import (
    CanvasConfig,
    ChannelRouting,
    LLMConfig,
    PrayerConfig,
    QuietHours,
    ReminderConfig,
    SelfMonitorConfig,
    Settings,
    StudyBlockConfig,
)
from sentinel.db.models import Assignment, Course, Event, SyncLog

CHICAGO = ZoneInfo("America/Chicago")


def _settings() -> Settings:
    return Settings(
        timezone=CHICAGO,
        reminders=ReminderConfig(
            offsets_hours=[168, 72, 24, 2],
            morning_of_hour=7,
            tiers={"168": 1, "72": 1, "24": 2, "morning_of": 2, "2": 3},
            ack_code_length=3,
        ),
        channels=ChannelRouting(tier_1=["pushover"], tier_2=["pushover", "twilio"], tier_3=["pushover", "twilio"]),
        quiet_hours=QuietHours(start=time(23, 0), end=time(7, 0)),
        llm=LLMConfig(provider="anthropic", model="claude-sonnet-4-6", max_tokens=4096),
        canvas=CanvasConfig(term_scope="future-only"),
        study_blocks=StudyBlockConfig(
            allow_weekend=True, default_hours_per_exam=12,
            min_block_minutes=45, max_block_minutes=120,
            buffer_minutes=15, exam_weight=3.0, assignment_weight=1.0,
            horizon_days=14,
            daily_window_start=time(8, 0), daily_window_end=time(22, 0),
        ),
        prayer=PrayerConfig(
            enabled=False, lat=0.0, lon=0.0, method=2, madhab=0,
            before_minutes=15, after_minutes=15, block_calendar=False, fetch_days_ahead=7,
        ),
        self_monitor=SelfMonitorConfig(canvas_sync_stale_hours=24, health_check_time=time(6, 45)),
        dry_run=True,
        env="test",
    )


@dataclass
class _FakeAssignment:
    id: int
    name: str
    due_at: Any = None
    description: str | None = None
    points_possible: float | None = None
    html_url: str | None = None


@dataclass
class _FakeEvent:
    id: int
    title: str
    start_at: Any
    end_at: Any = None
    location_name: str | None = None


@dataclass
class _FakeCourse:
    id: int
    name: str
    course_code: str
    end_at: Any = None
    assignments: list[_FakeAssignment] = field(default_factory=list)
    events: list[_FakeEvent] = field(default_factory=list)

    def get_assignments(self) -> list[_FakeAssignment]:
        return list(self.assignments)


@dataclass
class _FakeCanvas:
    courses: list[_FakeCourse]

    def get_courses(self, **_: Any) -> list[_FakeCourse]:
        return list(self.courses)

    def get_calendar_events(self, *, context_codes: list[str], all_events: bool = True) -> list[_FakeEvent]:
        out: list[_FakeEvent] = []
        for c in self.courses:
            if f"course_{c.id}" in context_codes:
                out.extend(c.events)
        return out


def _make_client_factory(courses: list[_FakeCourse]):
    def factory():
        return _FakeCanvas(courses)

    return factory


def test_sync_inserts_courses_assignments_events(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    due = now + timedelta(days=10)
    course = _FakeCourse(
        id=42,
        name="Biochemistry",
        course_code="COURSE 101",
        end_at=now + timedelta(days=60),
        assignments=[
            _FakeAssignment(id=101, name="Lab 1", due_at=due.isoformat().replace("+00:00", "Z"), points_possible=10),
        ],
        events=[
            _FakeEvent(id=201, title="Midterm Exam", start_at=(due + timedelta(days=7)).isoformat()),
        ],
    )

    counts = canvas_sync.sync_all(
        session, settings=cfg, client_factory=_make_client_factory([course]), now=now
    )
    assert counts.added == 3  # 1 course + 1 assignment + 1 event

    assert session.query(Course).count() == 1
    a = session.query(Assignment).one()
    assert a.canvas_id == 101
    assert a.due_at == due
    e = session.query(Event).one()
    assert e.event_type == "exam"

    log = session.query(SyncLog).one()
    assert log.status == "success"
    assert log.items_added == 3


def test_sync_is_idempotent(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    due = now + timedelta(days=10)
    course = _FakeCourse(
        id=42, name="Biochemistry", course_code="COURSE 101", end_at=now + timedelta(days=60),
        assignments=[_FakeAssignment(id=101, name="Lab 1", due_at=due)],
        events=[],
    )
    factory = _make_client_factory([course])

    first = canvas_sync.sync_all(session, settings=cfg, client_factory=factory, now=now)
    second = canvas_sync.sync_all(session, settings=cfg, client_factory=factory, now=now)
    assert first.added == 2
    assert second.added == 0
    assert second.updated == 0
    assert session.query(Course).count() == 1
    assert session.query(Assignment).count() == 1


def test_sync_detects_updates(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    due = now + timedelta(days=10)
    a = _FakeAssignment(id=101, name="Lab 1", due_at=due)
    course = _FakeCourse(
        id=42, name="Biochemistry", course_code="COURSE 101",
        end_at=now + timedelta(days=60), assignments=[a], events=[],
    )
    factory = _make_client_factory([course])
    canvas_sync.sync_all(session, settings=cfg, client_factory=factory, now=now)

    a.name = "Lab 1 (rescheduled)"
    a.due_at = due + timedelta(days=2)
    counts = canvas_sync.sync_all(session, settings=cfg, client_factory=factory, now=now)
    assert counts.updated >= 1
    row = session.query(Assignment).one()
    assert row.title == "Lab 1 (rescheduled)"
    assert row.due_at == due + timedelta(days=2)


def test_future_only_filter_excludes_past_term_courses(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    past = _FakeCourse(
        id=1, name="Past Course", course_code="OLD 1000",
        end_at=now - timedelta(days=30), assignments=[], events=[],
    )
    future = _FakeCourse(
        id=2, name="Future Course", course_code="SUM 2000",
        end_at=now + timedelta(days=30), assignments=[], events=[],
    )
    undated = _FakeCourse(
        id=3, name="Undated Course", course_code="FAL 3000",
        end_at=None, assignments=[], events=[],
    )

    canvas_sync.sync_all(
        session, settings=cfg, client_factory=_make_client_factory([past, future, undated]), now=now
    )
    codes = {c.code for c in session.query(Course).all()}
    assert codes == {"SUM 2000", "FAL 3000"}


def test_last_success_returns_most_recent(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    factory = _make_client_factory([])
    canvas_sync.sync_all(session, settings=cfg, client_factory=factory, now=now)
    canvas_sync.sync_all(session, settings=cfg, client_factory=factory, now=now + timedelta(hours=1))

    last = canvas_sync.last_success(session)
    assert last is not None
    assert last.status == "success"
    # second run's finished_at is later
    all_runs = session.query(SyncLog).order_by(SyncLog.started_at.desc()).all()
    assert last.id == all_runs[0].id
