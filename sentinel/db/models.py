"""SQLAlchemy 2.0 models.

All stored datetimes are UTC-aware. Convert to America/Chicago only at the
display layer. SQLite doesn't preserve tzinfo, so we set `timezone=True` and
rely on always-UTC discipline in the application code.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class UtcDateTime(TypeDecorator):
    """DateTime stored as UTC. Returns tz-aware datetimes on read.

    SQLite drops tzinfo on store. We require UTC in, and re-attach UTC out so
    all application code can rely on `dt.tzinfo is not None` being True.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            # Bare naive datetime: assume UTC (the caller's bug, but don't crash).
            return value
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


class Base(DeclarativeBase):
    pass


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), index=True)  # "COURSE 101"
    name: Mapped[str] = mapped_column(String(255))
    term: Mapped[str | None] = mapped_column(String(64), default=None)
    term_end_at: Mapped[datetime | None] = mapped_column(
        UtcDateTime(), default=None
    )  # used for future-only filtering
    canvas_course_id: Mapped[int | None] = mapped_column(Integer, unique=True, default=None)
    color: Mapped[str | None] = mapped_column(String(16), default=None)

    assignments: Mapped[list[Assignment]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )
    events: Mapped[list[Event]] = relationship(
        back_populates="course", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Course {self.code!r} canvas={self.canvas_course_id}>"


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = (
        UniqueConstraint("canvas_id", name="uq_assignment_canvas_id"),
        Index("ix_assignment_due_at", "due_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(512))
    description: Mapped[str | None] = mapped_column(Text, default=None)
    due_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), default=None)
    source: Mapped[str] = mapped_column(String(32))  # canvas|syllabus|manual
    canvas_id: Mapped[int | None] = mapped_column(Integer, default=None)
    points_possible: Mapped[float | None] = mapped_column(default=None)
    submitted_at: Mapped[datetime | None] = mapped_column(
        UtcDateTime(), default=None
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        UtcDateTime(), default=None
    )
    url: Mapped[str | None] = mapped_column(String(1024), default=None)

    course: Mapped[Course] = relationship(back_populates="assignments")

    def __repr__(self) -> str:
        return f"<Assignment {self.title!r} due={self.due_at}>"


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        UniqueConstraint("canvas_id", name="uq_event_canvas_id"),
        Index("ix_event_start_at", "start_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), default=None
    )
    title: Mapped[str] = mapped_column(String(512))
    event_type: Mapped[str] = mapped_column(String(32))  # exam|quiz|lecture|reading|other
    start_at: Mapped[datetime] = mapped_column(UtcDateTime())
    end_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), default=None)
    location: Mapped[str | None] = mapped_column(String(255), default=None)
    source: Mapped[str] = mapped_column(String(32))
    canvas_id: Mapped[int | None] = mapped_column(Integer, default=None)

    course: Mapped[Course | None] = relationship(back_populates="events")

    def __repr__(self) -> str:
        return f"<Event {self.title!r} start={self.start_at}>"


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (
        UniqueConstraint(
            "target_type",
            "target_id",
            "scheduled_at",
            "channel",
            name="uq_reminder_slot",
        ),
        Index("ix_reminder_scheduled_at", "scheduled_at"),
        Index("ix_reminder_sent_at", "sent_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    target_type: Mapped[str] = mapped_column(String(32))  # assignment|event|block
    target_id: Mapped[int] = mapped_column(Integer)
    scheduled_at: Mapped[datetime] = mapped_column(UtcDateTime())
    channel: Mapped[str] = mapped_column(String(32))  # sms|pushover
    tier: Mapped[int] = mapped_column(Integer)
    message: Mapped[str] = mapped_column(Text)
    ack_code: Mapped[str] = mapped_column(String(8))
    sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), default=None)
    acked_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), default=None)
    ack_method: Mapped[str | None] = mapped_column(String(32), default=None)
    send_error: Mapped[str | None] = mapped_column(Text, default=None)

    ack_entries: Mapped[list[AckLog]] = relationship(
        back_populates="reminder", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return (
            f"<Reminder id={self.id} tier={self.tier} channel={self.channel} "
            f"sched={self.scheduled_at} sent={self.sent_at} acked={self.acked_at}>"
        )


class AckLog(Base):
    __tablename__ = "ack_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    reminder_id: Mapped[int] = mapped_column(
        ForeignKey("reminders.id", ondelete="CASCADE"), index=True
    )
    acked_at: Mapped[datetime] = mapped_column(UtcDateTime())
    method: Mapped[str] = mapped_column(String(32))  # sms_reply|dashboard|cli

    reminder: Mapped[Reminder] = relationship(back_populates="ack_entries")


class Commitment(Base):
    """Fixed time commitments (<external commitment>, <work shift>s, prayer, other).

    `rrule` is an iCalendar RRULE string (RFC 5545) without the "RRULE:" prefix,
    e.g. "FREQ=WEEKLY;BYDAY=TU,TH;UNTIL=20260801T000000Z". For one-off events,
    leave rrule NULL and just use dtstart + duration_minutes.
    """

    __tablename__ = "commitments"
    __table_args__ = (Index("ix_commitment_dtstart", "dtstart"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(32))  # class|work|prayer|other
    dtstart: Mapped[datetime] = mapped_column(UtcDateTime())
    duration_minutes: Mapped[int] = mapped_column(Integer)
    rrule: Mapped[str | None] = mapped_column(Text, default=None)
    location: Mapped[str | None] = mapped_column(String(255), default=None)
    notes: Mapped[str | None] = mapped_column(Text, default=None)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime(), default=lambda: datetime.now(UTC)
    )

    def __repr__(self) -> str:
        return f"<Commitment {self.title!r} kind={self.kind} dtstart={self.dtstart}>"


class PrayerTime(Base):
    """One row per (local-date, prayer-name). Cached from Aladhan."""

    __tablename__ = "prayer_times"
    __table_args__ = (
        UniqueConstraint("date_local", "name", name="uq_prayer_slot"),
        Index("ix_prayer_at", "at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    date_local: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(16))  # fajr|dhuhr|asr|maghrib|isha
    at: Mapped[datetime] = mapped_column(UtcDateTime())
    prayed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), default=None)
    method: Mapped[str | None] = mapped_column(String(32), default=None)

    def __repr__(self) -> str:
        return f"<PrayerTime {self.name} {self.date_local} at={self.at}>"


class StudyBlock(Base):
    """Auto-scheduled study window. Re-planned daily; planned blocks for the
    rolling horizon are wiped and rebuilt by the scheduler. Done/skipped
    blocks persist for retrospection."""

    __tablename__ = "study_blocks"
    __table_args__ = (Index("ix_study_block_start", "start_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    course_id: Mapped[int | None] = mapped_column(
        ForeignKey("courses.id", ondelete="SET NULL"), default=None
    )
    target_type: Mapped[str | None] = mapped_column(String(32), default=None)  # exam|assignment|generic
    target_id: Mapped[int | None] = mapped_column(Integer, default=None)
    title: Mapped[str] = mapped_column(String(255))
    start_at: Mapped[datetime] = mapped_column(UtcDateTime())
    end_at: Mapped[datetime] = mapped_column(UtcDateTime())
    status: Mapped[str] = mapped_column(String(16), default="planned")  # planned|done|skipped
    weight: Mapped[float] = mapped_column(Float, default=1.0)

    def __repr__(self) -> str:
        return f"<StudyBlock {self.title!r} {self.start_at}-{self.end_at} {self.status}>"


class ParseLog(Base):
    """Audit log for syllabus ingest: conflicts with Canvas, parse errors, etc."""

    __tablename__ = "parse_log"
    __table_args__ = (Index("ix_parse_log_created", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_path: Mapped[str | None] = mapped_column(String(1024), default=None)
    kind: Mapped[str] = mapped_column(String(32))  # info|conflict|error
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime(), default=lambda: datetime.now(UTC)
    )

    def __repr__(self) -> str:
        return f"<ParseLog {self.kind}: {self.message[:60]}>"


class ConversationTurn(Base):
    """One SMS turn — inbound from user or outbound from Sentinel/agent.

    Used to give the LLM agent short-term memory ("I'll do it later" needs
    context from the prior reminder).
    """

    __tablename__ = "conversation_turns"
    __table_args__ = (Index("ix_conversation_created", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str] = mapped_column(String(32), index=True)
    direction: Mapped[str] = mapped_column(String(8))  # in|out
    body: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(32))  # reminder|agent|user|webhook
    created_at: Mapped[datetime] = mapped_column(
        UtcDateTime(), default=lambda: datetime.now(UTC)
    )

    def __repr__(self) -> str:
        return f"<ConversationTurn {self.direction} {self.phone}: {self.body[:40]}>"


class SyncLog(Base):
    __tablename__ = "sync_log"
    __table_args__ = (Index("ix_sync_log_finished_at", "finished_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))  # canvas|syllabus
    started_at: Mapped[datetime] = mapped_column(UtcDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(
        UtcDateTime(), default=None
    )
    status: Mapped[str] = mapped_column(String(16))  # running|success|error
    error_message: Mapped[str | None] = mapped_column(Text, default=None)
    items_added: Mapped[int] = mapped_column(Integer, default=0)
    items_updated: Mapped[int] = mapped_column(Integer, default=0)

    def __repr__(self) -> str:
        return (
            f"<SyncLog source={self.source} status={self.status} "
            f"added={self.items_added} updated={self.items_updated}>"
        )
