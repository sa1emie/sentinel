# Sentinel

Personal academic command center. Pulls Canvas, ingests syllabi, plans study blocks around your fixed commitments and prayer times, hunts you down with escalating reminders.

See [`SENTINEL_SPEC.md`](./SENTINEL_SPEC.md) for the full spec.

---

## What it does (today)

- **Canvas sync** — courses, assignments, calendar events. Idempotent. Filters to future-term courses.
- **Syllabus ingest** — feed it a PDF; Claude extracts assignments + exams. Canvas wins on date conflicts; conflicts logged for review.
- **Fixed commitments** — recurring or one-off (<external commitment>, <work shift>s, prayer, anything). RRULE-backed.
- **Prayer times** — 5 daily prayers cached locally from Aladhan (ISNA, Shafi). 3 reminders per prayer: 15 min before, at time, 15 min after ("did you pray?"). Acking flips `prayed_at`.
- **Study planner** — fills the gaps between commitments / classes / prayers with study blocks (45–120 min, 15 min buffer). Weighted toward exams, scaled by deadline urgency.
- **Reminder engine** — 7d / 3d / 1d / 7am day-of / 2h-before per assignment, tier-based tone (gentle → urgent → blunt).
- **Channels** — Twilio SMS + Pushover push. Quiet hours 23:00–07:00 CT suppress SMS for tier 1–2 (tier 3 always fires).
- **Twilio inbound webhook** — reply `ACK XK7` (or `PRAY XK7`, `Y XK7`, bare code) to acknowledge.
- **Self-monitor** — if Canvas sync stalls >24h, fires SMS + push.

---

## Setup

### 1. Install `uv`

```bash
brew install uv        # macOS
# or: curl -LsSf https://astral.sh/uv/install.sh | sh
```

### 2. Clone, install, init DB

```bash
git clone <repo> sentinel && cd sentinel
uv sync
cp .env.example .env   # fill in secrets
uv run sentinel db init
```

### 3. Fill `.env`

```
CANVAS_API_URL=https://uta.instructure.com
CANVAS_API_TOKEN=...     # Canvas → Account → Settings → New Access Token

ANTHROPIC_API_KEY=...    # for syllabus parsing

TWILIO_SID=AC...
TWILIO_AUTH_TOKEN=...
TWILIO_FROM=+1...        # your Twilio number
MY_PHONE=+1...           # E.164

PUSHOVER_USER_KEY=...
PUSHOVER_APP_TOKEN=...

SENTINEL_DRY_RUN=1       # 1 = log instead of send. Flip to 0 when ready.
```

### 4. First sync + plan

```bash
uv run sentinel sync               # pull from Canvas
uv run sentinel prayers refresh    # cache prayer times (14 days)
uv run sentinel study plan         # build study blocks
uv run sentinel morning            # see today
```

### 5. Run the scheduler

```bash
uv run sentinel run                # blocks; Ctrl-C to stop
# Or, install as a launchd agent (macOS):
./scripts/install-launchd.sh
```

---

## Daily use

```bash
sentinel morning                   # what's due / overdue / upcoming exams
sentinel prayers today             # today's 5 prayers + which you've prayed
sentinel study list                # next 7 days of planned study blocks
sentinel list assignments -u 14    # 14-day deadline view
sentinel ack XK7                   # acknowledge a reminder by code
```

To mark a study block done or skipped:

```bash
sentinel study done 12
sentinel study skip 13
```

---

## Adding a commitment

```bash
# One-off
sentinel commit add \
  --title "Doctor appointment" --kind other \
  --start "2026-05-08 14:00" --duration 60

# Recurring (<external commitment>, Tue+Thu 6-10pm, until Aug 1)
sentinel commit add \
  --title "<external commitment>" --kind class \
  --start "2026-04-28 18:00" --duration 240 \
  --rrule "FREQ=WEEKLY;BYDAY=TU,TH;UNTIL=20260801T000000Z"

# Scribe shift (one off, repeat as needed)
sentinel commit add \
  --title "Scribe shift" --kind work \
  --start "2026-05-03 07:00" --duration 600 \
  --location "<your employer>"

sentinel commit list
sentinel commit rm 4               # delete
sentinel commit disable 4          # keep history, ignore for planning
```

The study planner re-runs daily at 02:00 and avoids every active commitment + a 15-minute buffer.

---

## Ingesting a syllabus

```bash
uv run sentinel ingest-syllabus ~/Downloads/biol3315_syllabus.pdf
sentinel list parse-log            # see conflicts (Canvas wins on dates)
```

Claude pulls out items with dates; new items insert as `source=syllabus`. Items already in Canvas are matched by fuzzy title — if dates differ, Canvas wins and the conflict is logged.

---

## Twilio webhook

When you're ready for SMS replies to ack reminders:

1. Expose `POST /webhook/twilio/sms` publicly (Cloudflare Tunnel or ngrok).
2. In Twilio console → your phone number → "A MESSAGE COMES IN" → set webhook URL.
3. Reply formats accepted: `ACK XK7`, `PRAY XK7`, `Y XK7`, `DONE XK7`, or just `XK7`.

Run the FastAPI app:

```bash
uv run uvicorn sentinel.web.main:app --host 0.0.0.0 --port 8765
```

---

## Command reference

| Command | What |
| ------- | ---- |
| `sentinel sync` | Pull Canvas + regenerate reminders. |
| `sentinel morning` | Today's deadlines, overdue, upcoming exams. |
| `sentinel ingest-syllabus <pdf>` | Parse a syllabus PDF into the DB. |
| `sentinel ack <id\|code>` | Acknowledge a reminder. |
| `sentinel dispatch-now` | Force-fire any due reminders. |
| `sentinel regen-reminders` | Recompute reminder rows for all open assignments. |
| `sentinel run` | Start the scheduler (blocking). |
| `sentinel doctor` | Sanity-check config + per-command secret availability. |
| `sentinel db init \| path` | Apply migrations / print DB path. |
| `sentinel list assignments \| courses \| reminders \| parse-log` | Read-only listings. |
| `sentinel commit add \| list \| rm \| disable` | Manage fixed commitments. |
| `sentinel prayers refresh \| today` | Refresh prayer cache / view today's prayers. |
| `sentinel study plan \| list \| done <id> \| skip <id>` | Manage study blocks. |

---

## Scheduler jobs

| Job | Trigger | What |
| --- | ------- | ---- |
| `dispatch_reminders` | every 60s | Send reminders whose `scheduled_at <= now`. |
| `canvas_sync` | every 4h | Re-pull Canvas, regenerate reminders. |
| `prayer_refresh` | daily 01:00 | Refresh Aladhan cache + prayer reminders. |
| `study_plan` | daily 02:00 | Wipe + rebuild planned study blocks. |
| `health_check` | daily 06:45 | Alert if Canvas sync stale >24h. |

---

## Configuration

`config.yaml` controls everything non-secret: timezone, reminder cadence, channel routing per tier, quiet hours, prayer location/method, study block min/max/buffer/weights, daily window.

Defaults match the maintainer's setup (<your city, ST>, ISNA + Shafi, study window 08:00–22:00, 45–120 min blocks, exams weighted 3× assignments).

---

## Development

```bash
uv run pytest                       # 37 tests, in-memory SQLite
uv run ruff check sentinel tests    # lint
uv run alembic revision --autogenerate -m "msg"
uv run alembic upgrade head
```

`SENTINEL_DRY_RUN=1` suppresses outbound sends and logs the body instead. Always run dry-run first when changing copy or routing.

---

## Timezone

`America/Chicago` is hardcoded per spec. All datetimes stored UTC; conversion happens at the display layer. If you move, change `timezone:` in `config.yaml` and restart the scheduler.
