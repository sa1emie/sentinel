# Sentinel — Personal Academic Command Center

## What this is

A local-first academic command center for a college student juggling courses, work, and external commitments. It ingests Canvas, parses syllabi, builds a daily plan around fixed commitments and prayer times, and hunts you down with escalating reminders until you stay on track.


---

## Non-Negotiable Behaviors

- **Nothing silently fails.** If Canvas sync breaks, I want to know by SMS.
- **Aggressive by default.** Reminder tone is blunt, not polite. Example copy style: "COURSE 101 quiz due in 6 hours. You haven't opened it. Stop scrolling." — not "Friendly reminder that your quiz is coming up!"
- **Everything is acknowledgeable.** If I don't ack a reminder, escalation ramps.
- **Local-first.** SQLite is source of truth. No cloud dependency for core functionality.
- **Timezone: America/Chicago.** Hardcode it; don't infer.

---

## Tech Stack (Locked In)

- **Language:** Python 3.11+
- **Package manager:** `uv` (fast, modern)
- **Database:** SQLite via SQLAlchemy 2.0 + Alembic migrations
- **Web backend:** FastAPI
- **Web frontend:** HTMX + Tailwind (no React — keep it simple for Pi deployment later)
- **CLI:** Typer with Rich for pretty output
- **Scheduler:** APScheduler (persistent jobstore in SQLite)
- **Canvas:** `canvasapi` library
- **LLM for syllabus parsing:** Anthropic Python SDK (`anthropic`), model `claude-sonnet-4-6` (current stable). Runtime LLM client is behind a provider-agnostic interface so OpenAI / Gemini / a local model can be swapped in later via config.
- **SMS:** `twilio` Python SDK
- **Push notifications:** `python-pushover-open-client` or direct `requests` to Pushover API
- **PDF parsing:** `pypdf` for extraction, Claude API for structuring
- **Config:** `.env` file via `python-dotenv`, plus a `config.yaml` for non-secret settings
- **Testing:** `pytest` — write tests for the reminder engine and Canvas sync logic at minimum

---

## Project Structure

```
sentinel/
├── pyproject.toml
├── README.md
├── .env.example
├── config.yaml              # non-secret user config (class times, thresholds, etc.)
├── alembic/                 # db migrations
├── data/
│   ├── sentinel.db          # SQLite — gitignored
│   └── syllabi/             # uploaded PDFs — gitignored
├── sentinel/
│   ├── __init__.py
│   ├── cli.py               # Typer entrypoint: `sentinel morning`, `sentinel sync`, etc.
│   ├── config.py            # loads .env + config.yaml
│   ├── db/
│   │   ├── models.py        # SQLAlchemy models
│   │   └── session.py
│   ├── canvas/
│   │   └── sync.py          # pulls assignments, events, announcements
│   ├── syllabus/
│   │   ├── ingest.py        # PDF → text → Claude → structured entries
│   │   └── schema.py        # pydantic schema for parsed output
│   ├── schedule/
│   │   ├── fixed.py         # class times, work shifts, <external commitment>
│   │   └── study_blocks.py  # auto-schedule study time backward from exams
│   ├── reminders/
│   │   ├── engine.py        # escalation logic, ack tracking
│   │   ├── channels/
│   │   │   ├── twilio_sms.py
│   │   │   └── pushover.py
│   │   └── copy.py          # reminder message templates (blunt tone)
│   ├── briefing/
│   │   └── daily.py         # generates morning/midday/evening briefs
│   ├── web/
│   │   ├── main.py          # FastAPI app
│   │   ├── routes/
│   │   └── templates/       # Jinja2 + HTMX
│   └── scheduler/
│       └── jobs.py          # APScheduler job definitions
└── tests/
```

---

## Database Schema (Starting Point — refine as needed)

- **courses** — id, code (e.g. "COURSE 101"), name, term, canvas_course_id, color
- **assignments** — id, course_id, title, description, due_at, source (canvas/syllabus/manual), canvas_id, points_possible, submitted_at, completed_at
- **events** — id, course_id, title, event_type (exam/quiz/lecture/reading), start_at, end_at, location, source
- **fixed_commitments** — id, title, type (class/work/emt/personal), recurrence_rule (RRULE string), start_time, end_time, location
- **study_blocks** — id, course_id, assignment_id or event_id (target), scheduled_at, duration_minutes, status (planned/in_progress/completed/skipped)
- **reminders** — id, target_type (assignment/event/block), target_id, scheduled_at, channel (sms/pushover/both), tier (1/2/3/4), message, sent_at, acked_at, ack_method
- **ack_log** — id, reminder_id, acked_at, method (sms_reply/dashboard/cli)
- **sync_log** — id, source, started_at, finished_at, status, error_message, items_added, items_updated

---

## Phased Build

### Phase 1 — Foundations (build this first, top to bottom, usable before moving on)

**Goal:** End of Phase 1, I can run `sentinel sync`, `sentinel morning`, and receive deadline reminders via SMS + Pushover.

**Deliverables:**
1. Project scaffolding per the structure above, `uv` setup, Alembic initialized.
2. Database schema implemented for: courses, assignments, events, reminders, ack_log, sync_log.
3. Canvas sync module:
   - Reads `CANVAS_API_URL` (default `https://uta.instructure.com`) + `CANVAS_API_TOKEN` from `.env`.
   - Pulls active courses, assignments, and calendar events for the current term.
   - Idempotent: running twice doesn't duplicate.
   - Logs to `sync_log` table.
4. CLI commands via Typer:
   - `sentinel sync` — pull from Canvas.
   - `sentinel morning` — print today's deadlines, upcoming exams (next 14 days), and any overdue items. Use Rich for formatting.
   - `sentinel list assignments --upcoming 7` — list what's due in next N days.
   - `sentinel ack <reminder_id>` — manually ack.
5. Reminder engine (basic version):
   - For each assignment with a due_at, auto-schedule reminders at: 7 days, 3 days, 1 day, morning-of (7am), and 2 hours before deadline.
   - Tiers: T1 (7d/3d) gentle factual, T2 (1d/morning-of) urgent, T3 (2h) callout tone.
   - Persists to `reminders` table; APScheduler fires them.
6. Channels:
   - Twilio SMS — reads `TWILIO_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM`, `MY_PHONE` from env.
   - Pushover — reads `PUSHOVER_USER_KEY`, `PUSHOVER_APP_TOKEN`.
   - Both modules expose `send(message: str, priority: int)` interface.
7. Acknowledgment flow (MVP):
   - Each SMS includes a short ack code (e.g. "Reply ACK 7F3 to dismiss").
   - A tiny Twilio webhook endpoint in the FastAPI app receives replies and marks reminders acked.
   - If deploying Phase 1 without public webhook yet, document this as a known gap and make `sentinel ack` CLI command the stand-in.
8. Self-monitoring:
   - Daily health check at 6:45am: if Canvas sync hasn't succeeded in >24h, send SMS alert.
9. README with setup: Canvas token generation steps (institution-specific: Account → Settings → New Access Token), Twilio setup, Pushover setup, how to run `uv sync`, how to initialize DB, how to start the scheduler as a launchd agent on macOS.

**Acceptance criteria:**
- Fresh clone → follow README → within 30 minutes I can run `sentinel morning` and see real data from my Canvas account.
- A test assignment added to Canvas appears in SQLite after next `sentinel sync`.
- Reminders fire on schedule to both SMS and Pushover.

### Phase 2 — Calendar Brain

**Goal:** Upload syllabi, input fixed commitments, get auto-scheduled study blocks and a web dashboard.

**Deliverables:**
1. Syllabus ingestion:
   - `sentinel syllabus add <path.pdf> --course COURSE101` — extracts text, sends to Claude API with a structured prompt, parses out exam dates, quiz dates, reading schedule, assignment dates NOT already on Canvas.
   - Pydantic schema for the LLM response.
   - Preview-and-confirm flow: show parsed items, let me approve/edit before writing to DB.
2. Fixed commitments:
   - `sentinel schedule add` — interactive prompt to add recurring class times, <your employer> <work shift>s, and <external commitment> sessions.
   - Store as RRULE strings; expand to concrete slots when generating study blocks.
3. Study block auto-scheduler:
   - For each upcoming exam, look at configurable `hours_per_exam` (default 12, scaled by course weight).
   - Work backward from exam date, placing blocks in free slots (not during fixed commitments, not during existing study blocks).
   - Spaced: more frequent/longer blocks in the final week.
   - Run `sentinel plan --regenerate` to rebuild.
4. Web dashboard (FastAPI + HTMX + Tailwind):
   - `/` — today view: deadlines, study blocks, fixed commitments, weather-widget-style density.
   - `/week` — week grid.
   - `/exams` — upcoming exams with countdowns and total study hours scheduled.
   - `/courses/<code>` — per-course view.
   - One-click ack buttons on each reminder.
5. Study block reminders: SMS/Pushover 10 min before each block starts with the topic to study.

### Phase 3 — Hunt-Me-Down Mode

**Goal:** The system becomes genuinely hard to ignore.

**Deliverables:**
1. Escalation engine:
   - Each reminder tier has an ack window. Miss it → next tier fires sooner and louder.
   - T3 callout: if an assignment is within 4h of deadline and unacked, Pushover priority 2 (emergency, requires manual dismissal), plus SMS in blunt tone.
2. Midday (12pm) and evening (6pm) check-ins:
   - Midday: "You had 3 things due by now. 2 done. Still open: [title]. Do it."
   - Evening: tomorrow preview + today's compliance rate.
3. Compliance tracking:
   - `sentinel report` — weekly stats: ack rate, on-time assignment rate, study-block completion rate.
   - Web dashboard shows trendline.
4. Snooze limits: each reminder can be snoozed at most twice, each snooze max 1 hour.
5. "Ignored item" protocol: if an assignment passes its deadline unacked and unsubmitted, log it, surface on dashboard in red, and include in evening brief for 7 days.

### Phase 4 — Pi Migration

**Goal:** Move off my MacBook to an always-on Raspberry Pi so reminders don't depend on my laptop being open.

**Deliverables:**
1. Dockerfile + docker-compose.yml (one container for the scheduler/web, volume for SQLite and syllabi).
2. ARM64 compatibility verified.
3. Migration guide in README: rsync the SQLite DB, copy `.env`, `docker compose up -d`.
4. Optional: swap Claude API syllabus parsing for a local model (e.g. Llama 3.1 via Ollama). Keep it behind a config flag `syllabus_parser: claude | local`.

---

## What to Decide Yourself vs. What to Ask Me

**Decide yourself:**
- File naming, function signatures, internal code structure.
- Which migrations library flags to use.
- Default thresholds (e.g. 7/3/1/morning-of/2h reminder cadence — tweakable in config).
- Copy for reminder messages, as long as tone stays blunt.

**Ask me before proceeding:**
- If Canvas sync needs scopes I have to enable manually.
- If any phase's scope feels too large for a single iteration — propose a split.
- If you hit an ambiguity in the schema (e.g. how to represent a recurring quiz that shows up both on Canvas and in the syllabus — dedupe strategy).
- Before picking a default when I haven't specified (e.g. "should weekend study blocks be allowed by default?").

---

## Setup I'll Handle Before You Start Coding

I will provide, via `.env`, when prompted:
- `CANVAS_API_URL` and `CANVAS_API_TOKEN`
- `ANTHROPIC_API_KEY`
- `TWILIO_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM`, `MY_PHONE`
- `PUSHOVER_USER_KEY`, `PUSHOVER_APP_TOKEN`

Generate a `.env.example` with every required variable and a one-line comment on what it's for.

---

## First Thing to Do

Before writing any code, read this whole spec. Then:
1. Confirm the tech stack choices — flag any you'd push back on.
2. Propose the exact Phase 1 task breakdown as a checklist.
3. Ask me any blocking questions.
4. Then start Phase 1.

Build it like it matters. It does.
