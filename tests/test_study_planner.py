"""Study planner: free-slot detection, scoring, plan() end-to-end."""

from __future__ import annotations

from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

from sentinel.commitments import store as commit_store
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
from sentinel.db.models import Course, Event, StudyBlock
from sentinel.schedule import study

CHICAGO = ZoneInfo("America/Chicago")


def _settings() -> Settings:
    return Settings(
        timezone=CHICAGO,
        reminders=ReminderConfig(
            offsets_hours=[168, 72, 24, 2], morning_of_hour=7,
            tiers={"168": 1, "72": 1, "24": 2, "morning_of": 2, "2": 3},
            ack_code_length=3,
        ),
        channels=ChannelRouting(tier_1=["pushover"], tier_2=["pushover"], tier_3=["pushover"]),
        quiet_hours=QuietHours(start=time(23, 0), end=time(7, 0)),
        llm=LLMConfig(provider="anthropic", model="claude-sonnet-4-6", max_tokens=4096),
        canvas=CanvasConfig(term_scope="future-only"),
        study_blocks=StudyBlockConfig(
            allow_weekend=True, default_hours_per_exam=12,
            min_block_minutes=45, max_block_minutes=120,
            buffer_minutes=15, exam_weight=3.0, assignment_weight=1.0,
            horizon_days=7,
            daily_window_start=time(8, 0), daily_window_end=time(22, 0),
        ),
        prayer=PrayerConfig(
            enabled=False, lat=0.0, lon=0.0, method=2, madhab=0,
            before_minutes=15, after_minutes=15, block_calendar=False, fetch_days_ahead=7,
        ),
        self_monitor=SelfMonitorConfig(canvas_sync_stale_hours=24, health_check_time=time(6, 45)),
        dry_run=True, env="test",
    )


def test_plan_creates_blocks_for_upcoming_exam(session):
    settings = _settings()
    now = datetime(2026, 5, 1, 13, 0, tzinfo=UTC)  # Friday afternoon

    course = Course(code="BIO 101", name="Biology", canvas_course_id=1)
    session.add(course)
    session.flush()
    session.add(
        Event(
            course_id=course.id,
            title="Midterm 1",
            event_type="exam",
            start_at=datetime(2026, 5, 6, 14, 0, tzinfo=UTC),  # 5 days out
            source="canvas",
        )
    )
    session.commit()

    n = study.plan(session, settings=settings, now=now)
    assert n > 0
    blocks = session.query(StudyBlock).all()
    assert all(b.status == "planned" for b in blocks)
    # All blocks should land before the exam.
    exam_at = datetime(2026, 5, 6, 14, 0, tzinfo=UTC)
    assert all(b.end_at <= exam_at for b in blocks)
    # All blocks within configured day window
    for b in blocks:
        local_s = b.start_at.astimezone(CHICAGO).time()
        local_e = b.end_at.astimezone(CHICAGO).time()
        assert local_s >= time(8, 0)
        assert local_e <= time(22, 0)


def test_plan_avoids_commitment_intervals(session):
    settings = _settings()
    now = datetime(2026, 5, 1, 13, 0, tzinfo=UTC)

    course = Course(code="BIO 101", name="Biology", canvas_course_id=1)
    session.add(course)
    session.flush()
    session.add(
        Event(
            course_id=course.id,
            title="Quiz",
            event_type="quiz",
            start_at=datetime(2026, 5, 5, 14, 0, tzinfo=UTC),
            source="canvas",
        )
    )
    # <external commitment> blocks 6-10pm Mon
    commit_store.add(
        session,
        title="<external commitment>",
        kind="class",
        dtstart_local=datetime(2026, 5, 4, 18, 0, tzinfo=CHICAGO),
        duration_minutes=240,
        tz=CHICAGO,
    )
    session.commit()

    study.plan(session, settings=settings, now=now)
    blocks = session.query(StudyBlock).all()
    # No block may overlap 6-10pm Mon local
    busy_s = datetime(2026, 5, 4, 18, 0, tzinfo=CHICAGO).astimezone(UTC)
    busy_e = datetime(2026, 5, 4, 22, 0, tzinfo=CHICAGO).astimezone(UTC)
    for b in blocks:
        assert b.end_at <= busy_s or b.start_at >= busy_e
