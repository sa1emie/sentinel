"""Reminder engine: generation cadence, tier assignment, dispatch gating, ack."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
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
from sentinel.db.models import AckLog, Assignment, Course, Reminder
from sentinel.reminders import engine

CHICAGO = ZoneInfo("America/Chicago")


def _settings(**overrides) -> Settings:
    base = Settings(
        timezone=CHICAGO,
        reminders=ReminderConfig(
            offsets_hours=[168, 72, 24, 2],
            morning_of_hour=7,
            tiers={"168": 1, "72": 1, "24": 2, "morning_of": 2, "2": 3},
            ack_code_length=3,
        ),
        channels=ChannelRouting(
            tier_1=["pushover"],
            tier_2=["pushover", "twilio"],
            tier_3=["pushover", "twilio"],
        ),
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
    return base


class _FakeChannel:
    name = "fake"

    def __init__(self, *, name: str, fail: bool = False) -> None:
        self.name = name
        self.fail = fail
        self.sends: list[tuple[str, int]] = []

    def send(self, *, message: str, priority: int = 0) -> str:
        if self.fail:
            from sentinel.reminders.channels import ChannelError

            raise ChannelError("boom")
        self.sends.append((message, priority))
        return f"fake-{len(self.sends)}"


def _seed_assignment(session, *, due_at: datetime) -> Assignment:
    course = Course(code="COURSE 101", name="Biochemistry", canvas_course_id=1)
    session.add(course)
    session.flush()
    a = Assignment(
        course_id=course.id,
        title="Lab 2",
        due_at=due_at,
        source="canvas",
        canvas_id=100,
        points_possible=10,
    )
    session.add(a)
    session.flush()
    return a


def test_generation_creates_reminders_per_offset_and_channel(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    # Due 11:59pm CT on 2026-05-11 so morning-of (7am CT) is well before due.
    due_local = datetime(2026, 5, 11, 23, 59, tzinfo=CHICAGO)
    due = due_local.astimezone(UTC)
    a = _seed_assignment(session, due_at=due)

    n = engine.generate_reminders_for_assignment(session, a, settings=cfg, now=now)
    session.commit()

    rows = session.query(Reminder).all()
    # 4 offsets + 1 morning-of slot. Channels: 168→tier1 pushover (1),
    # 72→tier1 pushover (1), 24→tier2 pushover+twilio (2), morning-of→tier2
    # pushover+twilio (2), 2h→tier3 pushover+twilio (2). Total 8.
    assert n == 8
    assert len(rows) == 8

    tiers = sorted({r.tier for r in rows})
    assert tiers == [1, 2, 3]


def test_generation_is_idempotent(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    due = now + timedelta(days=10)
    a = _seed_assignment(session, due_at=due)

    engine.generate_reminders_for_assignment(session, a, settings=cfg, now=now)
    session.commit()
    before = session.query(Reminder).count()
    engine.generate_reminders_for_assignment(session, a, settings=cfg, now=now)
    session.commit()
    after = session.query(Reminder).count()
    assert before == after


def test_generation_skips_past_slots(session):
    cfg = _settings()
    due = datetime(2026, 5, 1, 23, 59, tzinfo=UTC)
    now = due - timedelta(hours=1)  # only the 2h offset is in the past
    a = _seed_assignment(session, due_at=due)

    engine.generate_reminders_for_assignment(session, a, settings=cfg, now=now)
    session.commit()
    # 7d, 3d, 1d all past. Morning-of is 7am CT = 12:00 UTC, which is before "now"
    # since now is 22:59 UTC. Only no future slots remain except the 2h one, but
    # 2h before due == 22:59 UTC, equal to now → excluded (scheduled_at > now).
    assert session.query(Reminder).count() == 0


def test_dispatch_sends_due_unsent_and_marks_sent(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    due = now + timedelta(hours=24)
    a = _seed_assignment(session, due_at=due)
    engine.generate_reminders_for_assignment(session, a, settings=cfg, now=now)
    session.commit()

    fake_pushover = _FakeChannel(name="pushover")
    fake_twilio = _FakeChannel(name="twilio")

    # Advance to the moment the 24h/morning-of reminders fire (well after the
    # 7d/3d slots). Dispatch everything with scheduled_at <= now.
    dispatch_now = due
    result = engine.dispatch_due_reminders(
        session,
        settings=cfg,
        now=dispatch_now,
        channels={"pushover": fake_pushover, "twilio": fake_twilio},
    )
    assert result["sent"] > 0
    assert result["errored"] == 0
    assert all(r.sent_at is not None for r in session.query(Reminder).all() if r.scheduled_at <= dispatch_now)


def test_dispatch_quiet_hours_skips_sms_lowtier(session):
    cfg = _settings()
    # Build a single SMS tier-2 reminder scheduled at 2am local.
    due_local = datetime(2026, 5, 1, 2, 0, tzinfo=CHICAGO) + timedelta(hours=1)  # 3am CT due
    due = due_local.astimezone(UTC)
    a = _seed_assignment(session, due_at=due)

    sms = Reminder(
        target_type="assignment",
        target_id=a.id,
        scheduled_at=due - timedelta(minutes=30),  # 2:30am CT
        channel="twilio",
        tier=2,
        message="wake up",
        ack_code="ABC",
    )
    session.add(sms)
    session.commit()

    fake_twilio = _FakeChannel(name="twilio")
    now = due - timedelta(minutes=15)  # 2:45am CT — inside quiet hours (23:00-07:00)
    result = engine.dispatch_due_reminders(
        session, settings=cfg, now=now, channels={"twilio": fake_twilio}
    )
    assert result["skipped_quiet"] == 1
    assert fake_twilio.sends == []


def test_dispatch_tier3_sms_ignores_quiet_hours(session):
    cfg = _settings()
    due_local = datetime(2026, 5, 1, 2, 30, tzinfo=CHICAGO)
    due = due_local.astimezone(UTC)
    a = _seed_assignment(session, due_at=due)

    sms = Reminder(
        target_type="assignment",
        target_id=a.id,
        scheduled_at=due - timedelta(hours=2),  # 12:30am CT
        channel="twilio",
        tier=3,
        message="last call",
        ack_code="XYZ",
    )
    session.add(sms)
    session.commit()

    fake_twilio = _FakeChannel(name="twilio")
    now = sms.scheduled_at  # 12:30am CT — quiet window
    result = engine.dispatch_due_reminders(
        session, settings=cfg, now=now, channels={"twilio": fake_twilio}
    )
    assert result["sent"] == 1
    assert result["skipped_quiet"] == 0
    assert len(fake_twilio.sends) == 1


def test_dispatch_records_errors_without_crashing(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    due = now + timedelta(hours=24)
    a = _seed_assignment(session, due_at=due)
    sms = Reminder(
        target_type="assignment",
        target_id=a.id,
        scheduled_at=now,
        channel="twilio",
        tier=3,
        message="x",
        ack_code="ABC",
    )
    session.add(sms)
    session.commit()

    fake_twilio = _FakeChannel(name="twilio", fail=True)
    result = engine.dispatch_due_reminders(
        session, settings=cfg, now=now, channels={"twilio": fake_twilio}
    )
    assert result["errored"] == 1
    session.refresh(sms)
    assert sms.send_error is not None
    assert sms.sent_at is None


def test_acknowledge_by_id_creates_ack_log(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    due = now + timedelta(days=7)
    a = _seed_assignment(session, due_at=due)
    engine.generate_reminders_for_assignment(session, a, settings=cfg, now=now)
    session.commit()

    r = session.query(Reminder).first()
    acked = engine.acknowledge(session, r.id, method="cli", now=now)
    assert acked is not None
    assert acked.acked_at == now
    assert acked.ack_method == "cli"
    assert session.query(AckLog).filter(AckLog.reminder_id == r.id).count() == 1


def test_find_unacked_by_code(session):
    cfg = _settings()
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    due = now + timedelta(days=7)
    a = _seed_assignment(session, due_at=due)
    engine.generate_reminders_for_assignment(session, a, settings=cfg, now=now)
    session.commit()

    r = session.query(Reminder).first()
    code = r.ack_code
    found = engine.find_unacked_by_code(session, code.lower())  # case-insensitive input
    assert found is not None
    assert found.id == r.id
