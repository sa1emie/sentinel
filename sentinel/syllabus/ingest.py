"""Syllabus PDF → structured assignments/exams via Claude.

Flow:
  1. Extract text with pypdf.
  2. Send to Anthropic with a strict JSON-output prompt.
  3. For each parsed item, look up matching course (by code or fuzzy name).
  4. For each item, check for a Canvas-sourced assignment with the same
     (course, fuzzy title). If one exists with a different due_at, log a
     conflict (Canvas wins per user policy 2026-04-24). If no Canvas match,
     insert as source="syllabus".
  5. Exams → Event rows (event_type="exam"), source="syllabus".

Idempotent re-ingest of the same PDF is safe because:
  - Assignments dedup on (course_id, title, source="syllabus") via fuzzy match
  - Events dedup on (course_id, title, start_at) for source="syllabus"
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from sentinel.config import Settings, load_settings, require_env
from sentinel.db.models import Assignment, Course, Event, ParseLog

logger = logging.getLogger(__name__)


# ---------- PDF text extraction ----------


def _extract_text(pdf_path: Path) -> str:
    from pypdf import PdfReader

    reader = PdfReader(str(pdf_path))
    parts = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception as e:
            logger.warning("page extract failed: %s", e)
    return "\n".join(parts)


# ---------- LLM call ----------

PROMPT = """You are extracting deadlines from a course syllabus.

Return ONLY valid JSON matching this schema (no prose, no markdown fences):
{{
  "course_code": "<short code like 'COURSE 101' or null>",
  "course_name": "<full title or null>",
  "items": [
    {{
      "title": "<short item name>",
      "kind": "assignment" | "exam" | "quiz",
      "due_at_local": "YYYY-MM-DD HH:MM" | null,
      "weight_pct": <number or null>,
      "notes": "<optional one-line note or null>"
    }}
  ]
}}

Rules:
- Local timezone is {tz}. If a time is missing, use 23:59.
- If only a date range is given for an exam, use the start date at 09:00.
- If a date is ambiguous or the year is missing, infer from the syllabus term.
- Skip items without a date you can determine.
- "kind" must be one of: assignment, exam, quiz.

Syllabus text:
\"\"\"
{body}
\"\"\"
"""


@dataclass
class ParsedItem:
    title: str
    kind: str
    due_at_local: datetime | None
    weight_pct: float | None
    notes: str | None


@dataclass
class ParsedSyllabus:
    course_code: str | None
    course_name: str | None
    items: list[ParsedItem]


def _parse_local(s: str | None, tz: ZoneInfo) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=tz)
    except ValueError:
        return None


def parse_with_claude(text: str, *, settings: Settings | None = None) -> ParsedSyllabus:
    settings = settings or load_settings()
    require_env("ANTHROPIC_API_KEY")
    from anthropic import Anthropic

    client = Anthropic()
    body = text[:60_000]  # generous cap; syllabi rarely exceed this
    prompt = PROMPT.format(tz=str(settings.timezone), body=body)
    msg = client.messages.create(
        model=settings.llm.model,
        max_tokens=settings.llm.max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    raw = "".join(b.text for b in msg.content if getattr(b, "type", None) == "text").strip()
    # Strip code fences if present.
    raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"LLM returned non-JSON: {e}\n---\n{raw[:500]}") from e

    items: list[ParsedItem] = []
    for it in data.get("items") or []:
        items.append(
            ParsedItem(
                title=str(it.get("title") or "").strip(),
                kind=str(it.get("kind") or "assignment").strip().lower(),
                due_at_local=_parse_local(it.get("due_at_local"), settings.timezone),
                weight_pct=(float(it["weight_pct"]) if it.get("weight_pct") is not None else None),
                notes=it.get("notes"),
            )
        )
    return ParsedSyllabus(
        course_code=data.get("course_code"),
        course_name=data.get("course_name"),
        items=[i for i in items if i.title and i.due_at_local is not None],
    )


# ---------- matching + persistence ----------


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def _fuzzy_eq(a: str, b: str) -> bool:
    """Cheap title equality: normalized substring or token-overlap >= 0.7."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    ta, tb = set(na.split()), set(nb.split())
    if not ta or not tb:
        return False
    overlap = len(ta & tb) / max(len(ta), len(tb))
    return overlap >= 0.7


def _match_course(
    session: Session, code: str | None, name: str | None
) -> Course | None:
    if code:
        c = session.scalar(select(Course).where(Course.code == code))
        if c is not None:
            return c
        ncode = _norm(code)
        for c in session.scalars(select(Course)):
            if _norm(c.code) == ncode or ncode in _norm(c.code):
                return c
    if name:
        nname = _norm(name)
        for c in session.scalars(select(Course)):
            if _fuzzy_eq(c.name, name) or nname in _norm(c.name):
                return c
    return None


@dataclass
class IngestResult:
    course: Course | None
    added: int = 0
    conflicts: int = 0
    skipped_no_match: int = 0
    parsed_total: int = 0


def persist(
    session: Session,
    parsed: ParsedSyllabus,
    *,
    source_path: str | None = None,
    settings: Settings | None = None,
) -> IngestResult:
    settings = settings or load_settings()
    course = _match_course(session, parsed.course_code, parsed.course_name)
    res = IngestResult(course=course, parsed_total=len(parsed.items))
    if course is None:
        session.add(
            ParseLog(
                source_path=source_path,
                kind="error",
                message=(
                    f"No course match for code={parsed.course_code!r} "
                    f"name={parsed.course_name!r}; ingest aborted."
                ),
            )
        )
        session.commit()
        return res

    for item in parsed.items:
        due_utc = item.due_at_local.astimezone(UTC) if item.due_at_local else None
        if due_utc is None:
            continue

        if item.kind == "exam" or item.kind == "quiz":
            existing_ev = None
            for ev in session.scalars(
                select(Event).where(Event.course_id == course.id, Event.event_type.in_(["exam", "quiz"]))
            ):
                if _fuzzy_eq(ev.title, item.title):
                    existing_ev = ev
                    break
            if existing_ev is not None:
                if existing_ev.start_at != due_utc and existing_ev.source == "canvas":
                    session.add(
                        ParseLog(
                            source_path=source_path,
                            kind="conflict",
                            message=(
                                f"[{course.code}] EXAM '{item.title}' — Canvas={existing_ev.start_at} "
                                f"vs syllabus={due_utc}. Canvas wins."
                            ),
                        )
                    )
                    res.conflicts += 1
                continue
            session.add(
                Event(
                    course_id=course.id,
                    title=item.title[:512],
                    event_type=item.kind,
                    start_at=due_utc,
                    source="syllabus",
                )
            )
            res.added += 1
            continue

        # assignment
        existing_assn = None
        for a in session.scalars(
            select(Assignment).where(Assignment.course_id == course.id)
        ):
            if _fuzzy_eq(a.title, item.title):
                existing_assn = a
                break
        if existing_assn is not None:
            if existing_assn.source == "canvas" and existing_assn.due_at != due_utc:
                session.add(
                    ParseLog(
                        source_path=source_path,
                        kind="conflict",
                        message=(
                            f"[{course.code}] '{item.title}' — Canvas={existing_assn.due_at} "
                            f"vs syllabus={due_utc}. Canvas wins."
                        ),
                    )
                )
                res.conflicts += 1
            continue
        session.add(
            Assignment(
                course_id=course.id,
                title=item.title[:512],
                due_at=due_utc,
                source="syllabus",
                points_possible=item.weight_pct,
                description=item.notes,
            )
        )
        res.added += 1

    session.add(
        ParseLog(
            source_path=source_path,
            kind="info",
            message=(
                f"[{course.code}] parsed={res.parsed_total} added={res.added} "
                f"conflicts={res.conflicts}"
            ),
        )
    )
    session.commit()
    return res


def ingest_pdf(
    session: Session, pdf_path: Path, *, settings: Settings | None = None
) -> IngestResult:
    settings = settings or load_settings()
    text = _extract_text(pdf_path)
    if not text.strip():
        raise ValueError(f"No text extracted from {pdf_path} (scanned PDF?)")
    parsed = parse_with_claude(text, settings=settings)
    return persist(session, parsed, source_path=str(pdf_path), settings=settings)
