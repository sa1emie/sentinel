"""Commitment store: CRUD + RRULE expansion."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sentinel.commitments import store

CHICAGO = ZoneInfo("America/Chicago")


def test_add_one_off_and_expand(session):
    c = store.add(
        session,
        title="<external commitment>",
        kind="class",
        dtstart_local=datetime(2026, 5, 5, 18, 0, tzinfo=CHICAGO),
        duration_minutes=120,
        tz=CHICAGO,
    )
    win_s = datetime(2026, 5, 1, tzinfo=UTC)
    win_e = datetime(2026, 5, 10, tzinfo=UTC)
    out = store.expand_one(c, window_start=win_s, window_end=win_e)
    assert len(out) == 1
    assert (out[0][1] - out[0][0]) == timedelta(minutes=120)


def test_rrule_expansion_weekly(session):
    c = store.add(
        session,
        title="Scribe shift",
        kind="work",
        dtstart_local=datetime(2026, 5, 4, 7, 0, tzinfo=CHICAGO),  # Monday
        duration_minutes=480,
        tz=CHICAGO,
        rrule="FREQ=WEEKLY;BYDAY=MO,WE,FR;COUNT=6",
    )
    win_s = datetime(2026, 5, 1, tzinfo=UTC)
    win_e = datetime(2026, 5, 31, tzinfo=UTC)
    out = store.expand_one(c, window_start=win_s, window_end=win_e)
    assert len(out) == 6


def test_remove_and_deactivate(session):
    c = store.add(
        session,
        title="Tmp",
        kind="other",
        dtstart_local=datetime(2026, 5, 5, 12, 0, tzinfo=CHICAGO),
        duration_minutes=30,
        tz=CHICAGO,
    )
    cid = c.id
    assert store.deactivate(session, cid)
    assert store.list_all(session, active_only=True) == []
    assert store.remove(session, cid)
    assert store.list_all(session, active_only=False) == []


def test_invalid_kind_rejected(session):
    import pytest

    with pytest.raises(ValueError):
        store.add(
            session,
            title="X",
            kind="not-a-kind",
            dtstart_local=datetime(2026, 5, 5, 12, 0, tzinfo=CHICAGO),
            duration_minutes=30,
            tz=CHICAGO,
        )
