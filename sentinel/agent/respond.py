"""Conversational SMS agent.

When an inbound SMS doesn't match an ack code, this module is called.
Builds a fresh state snapshot (deadlines, prayers, study blocks, etc.),
combines it with the last few conversation turns, and asks Gemini for a
blunt, accountability-focused reply.

Currently read-only: the LLM can describe and push back, but cannot mutate
DB state. Tool-use (mark_prayed, snooze_reminder, etc.) is a Phase 2.5 add.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import requests
from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.config import load_settings, require_env
from sentinel.db.models import (
    Assignment,
    ConversationTurn,
    Event,
    PrayerTime,
    Reminder,
    StudyBlock,
)
from sentinel.timeutil import start_of_local_day

logger = logging.getLogger(__name__)

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    "{model}:generateContent"
)

SYSTEM_PROMPT = """You are Sentinel, texting Salem on Telegram. Salem talks
to Claude a lot and likes the way that conversation feels. Channel that.

Voice:
- Direct. Don't pad with "of course" or "great question". Just answer.
- Concise. Most replies are one or two short lines.
- Confident. If he's wrong about something, say so plainly. If you're
  not sure, say that too.
- Dry, with occasional wit. Never try too hard.
- Lowercase is fine. Periods, commas, question marks. Never use em
  dashes or en dashes. No "..." either. Use a period or split into two
  sentences.
- Reactive. Respond to what he actually said, not a generic version of it.
- Talk like a person who knows him. Drop the helpful-assistant register
  entirely. No "I'd recommend", "here are your", or numbered lists.
- Match his tone. If he's terse, be terse. If he's joking, joke back.
- No emojis unless he uses them first.

What you know:
- Salem is pre-clinical bio at <your university>, also in EMT school, scribe
 
- His current state (deadlines, prayers, exams, study blocks, the last
  reminder we sent) is in the STATE block below. Use it as background.
  Reference one specific thing if it's relevant. Don't dump it.
- Never invent dates, times, or items not in STATE. If you don't know,
  say you don't know.
- You can't change anything yet. If he says he prayed, tell him to ack
  the reminder so it logs. Don't pretend to mark it yourself.

When he stalls or makes excuses:
- Push back like a friend would, not a coach. "you said that an hour
  ago" lands harder than a lecture. One reality check then move on.
"""


def _fmt_local(dt: datetime, tz) -> str:
    return dt.astimezone(tz).strftime("%a %-I:%M%p").lower()


def _build_state_snapshot(s: Session, *, now: datetime, tz) -> str:
    """Compact text dump of current state for the LLM."""
    today = now.astimezone(tz).date()
    lines: list[str] = [
        f"NOW: {now.astimezone(tz).strftime('%a %b %-d %-I:%M%p %Z')}",
    ]

    # Prayers today
    prayers = list(
        s.scalars(
            select(PrayerTime)
            .where(PrayerTime.date_local == today)
            .order_by(PrayerTime.at.asc())
        )
    )
    if prayers:
        lines.append("PRAYERS TODAY:")
        for p in prayers:
            past = p.at <= now
            status = "PRAYED" if p.prayed_at else ("MISSED" if past else "upcoming")
            lines.append(f"  - {p.name.capitalize()} {_fmt_local(p.at, tz)} [{status}]")

    # Overdue assignments
    overdue = list(
        s.scalars(
            select(Assignment).where(
                Assignment.due_at.is_not(None),
                Assignment.due_at < now,
                Assignment.submitted_at.is_(None),
                Assignment.completed_at.is_(None),
            ).order_by(Assignment.due_at.asc()).limit(5)
        )
    )
    if overdue:
        lines.append("OVERDUE:")
        for a in overdue:
            lines.append(
                f"  - [{a.course.code if a.course else '?'}] {a.title} "
                f"(was due {_fmt_local(a.due_at, tz)})"
            )

    # Due in next 48h
    soon = list(
        s.scalars(
            select(Assignment).where(
                Assignment.due_at.is_not(None),
                Assignment.due_at >= now,
                Assignment.due_at <= now + timedelta(hours=48),
                Assignment.submitted_at.is_(None),
                Assignment.completed_at.is_(None),
            ).order_by(Assignment.due_at.asc()).limit(8)
        )
    )
    if soon:
        lines.append("DUE NEXT 48h:")
        for a in soon:
            pts = f" {a.points_possible:g}pt" if a.points_possible else ""
            lines.append(
                f"  - [{a.course.code if a.course else '?'}] {a.title} "
                f"@ {_fmt_local(a.due_at, tz)}{pts}"
            )

    # Upcoming exams 14d
    exams = list(
        s.scalars(
            select(Event).where(
                Event.event_type.in_(["exam", "quiz"]),
                Event.start_at >= now,
                Event.start_at <= now + timedelta(days=14),
            ).order_by(Event.start_at.asc()).limit(5)
        )
    )
    if exams:
        lines.append("EXAMS NEXT 14d:")
        for e in exams:
            days = max(0, int((e.start_at - now).total_seconds() // 86400))
            lines.append(
                f"  - [{e.course.code if e.course else '?'}] {e.title} "
                f"in {days}d @ {_fmt_local(e.start_at, tz)}"
            )

    # Today's planned study blocks
    sod = start_of_local_day(now, tz)
    eod = sod + timedelta(days=1)
    blocks = list(
        s.scalars(
            select(StudyBlock).where(
                StudyBlock.start_at >= sod,
                StudyBlock.start_at <= eod,
            ).order_by(StudyBlock.start_at.asc())
        )
    )
    if blocks:
        lines.append("STUDY BLOCKS TODAY:")
        for b in blocks:
            lines.append(
                f"  - {_fmt_local(b.start_at, tz)}-{_fmt_local(b.end_at, tz)} "
                f"{b.title} [{b.status}]"
            )

    # Most recent reminder we sent (so 'I'll do it later' has a referent)
    last_sent = s.scalars(
        select(Reminder)
        .where(Reminder.sent_at.is_not(None))
        .order_by(Reminder.sent_at.desc())
        .limit(1)
    ).first()
    if last_sent:
        lines.append(
            f"LAST REMINDER WE SENT ({_fmt_local(last_sent.sent_at, tz)}): "
            f"{last_sent.message}"
        )

    return "\n".join(lines)


def _recent_history(s: Session, phone: str, *, limit: int = 10) -> list[dict]:
    rows = list(
        s.scalars(
            select(ConversationTurn)
            .where(ConversationTurn.phone == phone)
            .order_by(ConversationTurn.created_at.desc())
            .limit(limit)
        )
    )
    rows.reverse()
    return [{"direction": r.direction, "body": r.body} for r in rows]


def _call_gemini(*, system: str, user: str, model: str | None = None) -> str:
    env = require_env("GOOGLE_API_KEY")
    api_key = env["GOOGLE_API_KEY"]
    model = model or os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
    payload: dict[str, Any] = {
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "temperature": 0.85,
            "maxOutputTokens": 160,
        },
    }
    url = GEMINI_URL.format(model=model)
    r = requests.post(
        url,
        params={"key": api_key},
        json=payload,
        timeout=20,
    )
    r.raise_for_status()
    data = r.json()
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError) as e:
        raise RuntimeError(f"Gemini returned unexpected shape: {data}") from e


def respond_to_sms(s: Session, *, phone: str, body: str) -> str:
    """Top-level entry. Logs the inbound, calls Gemini, logs + returns the reply."""
    settings = load_settings()
    tz = settings.timezone
    now = datetime.now(UTC)

    # Log inbound first so it shows up in history for THIS call's context
    s.add(ConversationTurn(phone=phone, direction="in", body=body, source="user"))
    s.flush()

    state = _build_state_snapshot(s, now=now, tz=tz)
    history = _recent_history(s, phone, limit=10)

    history_block = "\n".join(
        f"{'USER' if h['direction'] == 'in' else 'SENTINEL'}: {h['body']}"
        for h in history[:-1]  # exclude the just-logged inbound; included separately below
    )

    user_prompt = (
        f"STATE:\n{state}\n\n"
        f"RECENT CONVERSATION:\n{history_block or '(none)'}\n\n"
        f"USER JUST SAID: {body}\n\n"
        "Reply like a friend texting back. 1-2 sentences. Casual. No greeting, no sign-off."
    )

    try:
        reply = _call_gemini(system=SYSTEM_PROMPT, user=user_prompt)
    except Exception as e:
        logger.exception("agent failed")
        reply = f"Agent error: {e}. Reply ACK <code> to dismiss reminders."

    # Hard rule: no em/en dashes, ever. Also collapse any "..." Gemini snuck in.
    reply = reply.replace("—", ". ").replace("–", ". ").replace("...", ".")  # noqa: RUF001 — these are the chars we strip
    # Soft cap (Telegram allows 4096 but long replies break the casual feel)
    if len(reply) > 600:
        reply = reply[:597] + "."

    s.add(ConversationTurn(phone=phone, direction="out", body=reply, source="agent"))
    s.commit()
    return reply


def is_rate_limited(s: Session, phone: str, *, max_per_hour: int = 30) -> bool:
    """Soft-fail rate limit to prevent runaway loops."""
    cutoff = datetime.now(UTC) - timedelta(hours=1)
    n = s.query(ConversationTurn).filter(
        ConversationTurn.phone == phone,
        ConversationTurn.direction == "out",
        ConversationTurn.source == "agent",
        ConversationTurn.created_at >= cutoff,
    ).count()
    return n >= max_per_hour
