"""Tests for reminder copy + ack-code generation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sentinel.reminders import copy

CHICAGO = ZoneInfo("America/Chicago")


def test_ack_code_length_and_alphabet():
    for _ in range(500):
        code = copy.generate_ack_code(3)
        assert len(code) == 3
        assert all(c in copy.ACK_ALPHABET for c in code)
        # No ambiguous characters.
        assert not any(c in "01OILoil" for c in code)


def test_ack_code_collision_is_rare():
    """29k-ish space: 500 draws collide rarely. We just require >95% unique."""
    codes = {copy.generate_ack_code(3) for _ in range(500)}
    assert len(codes) > 475


def test_humanize_delta_buckets():
    now = datetime(2026, 5, 1, 12, 0, tzinfo=UTC)
    assert copy._humanize_delta(now + timedelta(minutes=30), now) == "in 30m"
    assert copy._humanize_delta(now + timedelta(hours=5), now) == "in 5h"
    assert copy._humanize_delta(now + timedelta(days=3), now) == "in 3d"
    assert copy._humanize_delta(now - timedelta(hours=2), now) == "overdue 2h"
    assert copy._humanize_delta(now - timedelta(minutes=5), now) == "overdue 5m"


def test_render_tier1_is_gentle():
    due = datetime(2026, 5, 10, 23, 59, tzinfo=UTC)
    now = due - timedelta(days=7)
    msg = copy.render(
        tier=1,
        offset_hours=168,
        is_morning_of=False,
        course_code="COURSE 101",
        title="Lab Report 2",
        due_at=due,
        ack_code="7F3",
        tz=CHICAGO,
        now=now,
    )
    assert "COURSE 101" in msg
    assert "Lab Report 2" in msg
    assert "ACK 7F3" in msg
    assert "Stop scrolling" not in msg  # not blunt yet


def test_render_tier3_is_blunt():
    due = datetime(2026, 5, 10, 23, 59, tzinfo=UTC)
    now = due - timedelta(hours=2)
    msg = copy.render(
        tier=3,
        offset_hours=2,
        is_morning_of=False,
        course_code="COURSE 101",
        title="Quiz 4",
        due_at=due,
        ack_code="XYZ",
        tz=CHICAGO,
        now=now,
    )
    assert "Stop scrolling" in msg
    assert "COURSE 101" in msg
    assert "ACK XYZ" in msg


def test_render_morning_of_mentions_today():
    due = datetime(2026, 5, 10, 23, 59, tzinfo=UTC)
    now = due.replace(hour=12)  # 7am CT = 12:00 UTC
    msg = copy.render(
        tier=2,
        offset_hours=None,
        is_morning_of=True,
        course_code="COURSE 101",
        title="Reading",
        due_at=due,
        ack_code="ABC",
        tz=CHICAGO,
        now=now,
    )
    assert "DUE TODAY" in msg
