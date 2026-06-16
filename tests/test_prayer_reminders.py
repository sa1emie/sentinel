"""Prayer reminder generation + ack-marks-prayed flow."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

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
from sentinel.db.models import PrayerTime, Reminder
from sentinel.reminders import engine, prayer

CHICAGO = ZoneInfo("America/Chicago")


def _settings(prayer_enabled: bool = True) -> Settings:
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
            enabled=prayer_enabled, lat=32.7, lon=-97.1, method=2, madhab=0,
            before_minutes=15, after_minutes=15, block_calendar=True, fetch_days_ahead=7,
        ),
        self_monitor=SelfMonitorConfig(canvas_sync_stale_hours=24, health_check_time=time(6, 45)),
        dry_run=True, env="test",
    )


def test_generates_three_slots_per_prayer(session):
    settings = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    p = PrayerTime(
        date_local=date(2026, 5, 1),
        name="maghrib",
        at=now + timedelta(hours=8),
    )
    session.add(p)
    session.commit()

    n = prayer.generate_for_prayer(session, p, settings=settings, now=now)
    # 3 slots x 1 channel
    assert n == 3
    slots = session.query(Reminder).filter_by(target_type="prayer", target_id=p.id).all()
    sched_offsets = sorted([(r.scheduled_at - p.at).total_seconds() for r in slots])
    assert sched_offsets == [-900, 0, 900]


def test_ack_marks_prayed(session):
    settings = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    p = PrayerTime(date_local=date(2026, 5, 1), name="asr", at=now + timedelta(hours=4))
    session.add(p)
    session.commit()
    prayer.generate_for_prayer(session, p, settings=settings, now=now)
    after = session.query(Reminder).filter_by(target_type="prayer", target_id=p.id).order_by(Reminder.scheduled_at.desc()).first()
    assert after is not None

    engine.acknowledge(session, after.id, method="sms_reply")
    session.refresh(p)
    assert p.prayed_at is not None


def test_disabled_skips_generation(session):
    settings = _settings(prayer_enabled=False)
    p = PrayerTime(date_local=date(2026, 5, 1), name="fajr", at=datetime(2026, 5, 1, 11, 0, tzinfo=UTC))
    session.add(p)
    session.commit()
    n = prayer.generate_for_prayer(session, p, settings=settings, now=datetime(2026, 5, 1, 5, 0, tzinfo=UTC))
    assert n == 0
