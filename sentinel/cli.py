"""Sentinel command-line entrypoint.

`uv run sentinel <command>` or, after `uv sync`, `sentinel <command>` via the
console-script hook declared in pyproject.toml.
"""

from __future__ import annotations

import logging
import subprocess
import sys
from datetime import UTC, datetime, timedelta

import typer
from rich.console import Console
from rich.table import Table
from sqlalchemy import select

from sentinel.canvas import sync as canvas_sync
from sentinel.commitments import store as commit_store
from sentinel.config import (
    CONFIG_PATH,
    DATA_DIR,
    DB_PATH,
    PROJECT_ROOT,
    MissingEnvError,
    load_settings,
    require_env,
)
from sentinel.db.models import (
    Assignment,
    Course,
    Event,
    ParseLog,
    PrayerTime,
    Reminder,
    StudyBlock,
)
from sentinel.db.session import session_scope
from sentinel.prayer import times as prayer_times
from sentinel.reminders import engine as reminder_engine
from sentinel.reminders import prayer as prayer_rem
from sentinel.schedule import study as study_planner
from sentinel.scheduler.jobs import run_blocking
from sentinel.syllabus import ingest as syllabus_ingest

app = typer.Typer(
    add_completion=False,
    help="Sentinel — personal academic command center.",
    no_args_is_help=True,
)
db_app = typer.Typer(help="Database management.", no_args_is_help=True)
list_app = typer.Typer(help="Read-only listings.", no_args_is_help=True)
commit_app = typer.Typer(help="Manage fixed commitments.", no_args_is_help=True)
prayer_app = typer.Typer(help="Prayer time cache + reminders.", no_args_is_help=True)
study_app = typer.Typer(help="Study-block planner.", no_args_is_help=True)
app.add_typer(db_app, name="db")
app.add_typer(list_app, name="list")
app.add_typer(commit_app, name="commit")
app.add_typer(prayer_app, name="prayers")
app.add_typer(study_app, name="study")

console = Console()


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )


@app.callback()
def main(
    verbose: bool = typer.Option(False, "-v", "--verbose", help="Enable DEBUG logging."),
) -> None:
    _configure_logging(verbose)


# ---------- db ----------


@db_app.command("init")
def db_init() -> None:
    """Apply all Alembic migrations. Creates data/sentinel.db if needed."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    alembic_ini = PROJECT_ROOT / "alembic.ini"
    if not alembic_ini.exists():
        console.print("[red]alembic.ini missing — run from the project root.[/red]")
        raise typer.Exit(code=1)
    console.print("[cyan]Applying migrations...[/cyan]")
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
    )
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    if result.returncode != 0:
        raise typer.Exit(code=result.returncode)
    console.print(f"[green]DB ready at {DB_PATH}[/green]")


@db_app.command("path")
def db_path() -> None:
    """Print the SQLite file path (for piping into sqlite3, Datasette, etc.)."""
    console.print(str(DB_PATH))


# ---------- sync ----------


@app.command()
def sync(
    regenerate_reminders: bool = typer.Option(
        True, help="Run reminder generation after sync."
    ),
) -> None:
    """Pull courses / assignments / events from Canvas."""
    try:
        with session_scope() as s:
            counts = canvas_sync.sync_all(s)
            console.print(
                f"[green]Canvas sync: +{counts.added} added, ~{counts.updated} updated.[/green]"
            )
        if regenerate_reminders:
            with session_scope() as s:
                n = reminder_engine.generate_for_all_pending_assignments(s)
            console.print(f"[green]Scheduled {n} new reminders.[/green]")
    except MissingEnvError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=2) from e


# ---------- morning ----------


@app.command()
def morning() -> None:
    """Today's deadlines + upcoming exams (14d) + any overdue items."""
    settings = load_settings()
    now = datetime.now(UTC)
    today_local = now.astimezone(settings.timezone).date()
    end_of_today = datetime.combine(today_local, datetime.max.time()).replace(
        tzinfo=settings.timezone
    ).astimezone(UTC)
    horizon = now + timedelta(days=14)

    with session_scope() as s:
        today_due = list(
            s.scalars(
                select(Assignment)
                .where(
                    Assignment.due_at.is_not(None),
                    Assignment.due_at >= now,
                    Assignment.due_at <= end_of_today,
                    Assignment.submitted_at.is_(None),
                    Assignment.completed_at.is_(None),
                )
                .order_by(Assignment.due_at.asc())
            )
        )
        overdue = list(
            s.scalars(
                select(Assignment)
                .where(
                    Assignment.due_at.is_not(None),
                    Assignment.due_at < now,
                    Assignment.submitted_at.is_(None),
                    Assignment.completed_at.is_(None),
                )
                .order_by(Assignment.due_at.asc())
            )
        )
        exams = list(
            s.scalars(
                select(Event)
                .where(
                    Event.event_type.in_(["exam", "quiz"]),
                    Event.start_at >= now,
                    Event.start_at <= horizon,
                )
                .order_by(Event.start_at.asc())
            )
        )

        console.rule(f"[bold]{today_local.strftime('%A, %B %d')}[/bold]")

        _print_assignments("Due today", today_due, settings.timezone, urgent=True)
        _print_assignments("Overdue", overdue, settings.timezone, urgent=True)
        _print_events("Exams / quizzes (next 14 days)", exams, settings.timezone)

    last = None
    with session_scope() as s:
        last = canvas_sync.last_success(s)
    if last and last.finished_at:
        delta = datetime.now(UTC) - last.finished_at
        hours = int(delta.total_seconds() // 3600)
        if hours >= settings.self_monitor.canvas_sync_stale_hours:
            console.print(f"[yellow]Canvas sync is {hours}h stale. Run `sentinel sync`.[/yellow]")


def _print_assignments(heading: str, items: list[Assignment], tz, urgent: bool) -> None:
    if not items:
        return
    style = "red" if urgent else "cyan"
    table = Table(title=heading, title_style=f"bold {style}", show_lines=False)
    table.add_column("Course", style="bold")
    table.add_column("Title")
    table.add_column("Due")
    table.add_column("Pts", justify="right")
    for a in items:
        when = a.due_at.astimezone(tz).strftime("%b %-d %-I:%M%p") if a.due_at else "—"
        pts = f"{a.points_possible:g}" if a.points_possible else ""
        code = a.course.code if a.course else "?"
        table.add_row(code, a.title, when, pts)
    console.print(table)


def _print_events(heading: str, items: list[Event], tz) -> None:
    if not items:
        return
    table = Table(title=heading, title_style="bold magenta")
    table.add_column("Course", style="bold")
    table.add_column("Title")
    table.add_column("Type")
    table.add_column("When")
    for e in items:
        code = e.course.code if e.course else "—"
        when = e.start_at.astimezone(tz).strftime("%b %-d %-I:%M%p")
        table.add_row(code, e.title, e.event_type, when)
    console.print(table)


# ---------- list ----------


@list_app.command("assignments")
def list_assignments(
    upcoming: int = typer.Option(7, "--upcoming", "-u", help="Days ahead to include."),
    include_done: bool = typer.Option(False, help="Include submitted/completed."),
) -> None:
    """List assignments due in the next N days."""
    settings = load_settings()
    now = datetime.now(UTC)
    horizon = now + timedelta(days=upcoming)
    with session_scope() as s:
        stmt = (
            select(Assignment)
            .where(Assignment.due_at.is_not(None), Assignment.due_at >= now, Assignment.due_at <= horizon)
            .order_by(Assignment.due_at.asc())
        )
        if not include_done:
            stmt = stmt.where(
                Assignment.submitted_at.is_(None), Assignment.completed_at.is_(None)
            )
        items = list(s.scalars(stmt))
        _print_assignments(f"Next {upcoming} days", items, settings.timezone, urgent=False)


@list_app.command("courses")
def list_courses() -> None:
    """List synced courses."""
    settings = load_settings()
    with session_scope() as s:
        rows = list(s.scalars(select(Course).order_by(Course.code.asc())))
        if not rows:
            console.print("[yellow]No courses yet — run `sentinel sync`.[/yellow]")
            return
        table = Table(title="Courses")
        table.add_column("Code", style="bold")
        table.add_column("Name")
        table.add_column("Term ends")
        table.add_column("Canvas ID", justify="right")
        for c in rows:
            end = (
                c.term_end_at.astimezone(settings.timezone).strftime("%Y-%m-%d")
                if c.term_end_at
                else "—"
            )
            table.add_row(c.code, c.name, end, str(c.canvas_course_id or ""))
        console.print(table)


@list_app.command("reminders")
def list_reminders(
    pending: bool = typer.Option(True, "--pending/--all", help="Only unsent."),
    limit: int = 20,
) -> None:
    """List scheduled reminders."""
    settings = load_settings()
    with session_scope() as s:
        stmt = select(Reminder).order_by(Reminder.scheduled_at.asc()).limit(limit)
        if pending:
            stmt = stmt.where(Reminder.sent_at.is_(None))
        rows = list(s.scalars(stmt))
        if not rows:
            console.print("[dim]No reminders to show.[/dim]")
            return
        table = Table(title="Reminders")
        table.add_column("ID", justify="right")
        table.add_column("When")
        table.add_column("Ch", style="cyan")
        table.add_column("T", justify="right")
        table.add_column("Ack", style="yellow")
        table.add_column("Message", overflow="fold")
        for r in rows:
            when = r.scheduled_at.astimezone(settings.timezone).strftime("%a %b %-d %-I:%M%p")
            status = (
                "acked"
                if r.acked_at
                else ("sent" if r.sent_at else ("ERR" if r.send_error else "pending"))
            )
            ack = r.ack_code + (f" ({status})" if status != "pending" else "")
            table.add_row(
                str(r.id), when, r.channel, str(r.tier), ack, r.message[:80]
            )
        console.print(table)


# ---------- ack ----------


@app.command()
def ack(target: str = typer.Argument(..., help="Reminder ID or ack-code.")) -> None:
    """Acknowledge a reminder by numeric id or 3-char code."""
    with session_scope() as s:
        if target.isdigit():
            r = reminder_engine.acknowledge(s, int(target), method="cli")
            if r is None:
                console.print(f"[red]No reminder with id {target}.[/red]")
                raise typer.Exit(code=1)
        else:
            found = reminder_engine.find_unacked_by_code(s, target)
            if found is None:
                console.print(f"[red]No unacked reminder with code {target.upper()}.[/red]")
                raise typer.Exit(code=1)
            r = reminder_engine.acknowledge(s, found.id, method="cli")
        assert r is not None
        console.print(f"[green]Acked reminder #{r.id} ({r.ack_code}).[/green]")


# ---------- dispatch / run ----------


@app.command("dispatch-now")
def dispatch_now() -> None:
    """Fire all reminders whose scheduled_at <= now. Useful for manual testing."""
    with session_scope() as s:
        result = reminder_engine.dispatch_due_reminders(s)
    console.print(
        f"[green]sent={result['sent']} skipped_quiet={result['skipped_quiet']} "
        f"errored={result['errored']}[/green]"
    )


@app.command("regen-reminders")
def regen_reminders() -> None:
    """Regenerate reminder rows for all open assignments (safe; idempotent)."""
    with session_scope() as s:
        n = reminder_engine.generate_for_all_pending_assignments(s)
    console.print(f"[green]Scheduled {n} new reminders.[/green]")


@app.command()
def run() -> None:
    """Start the scheduler (long-running). Blocks. Ctrl-C to stop."""

    console.print("[cyan]Starting Sentinel scheduler. Ctrl-C to stop.[/cyan]")
    run_blocking()


@app.command()
def doctor() -> None:
    """Sanity-check config, DB, and secret availability for each command."""
    problems: list[str] = []
    if not CONFIG_PATH.exists():
        problems.append(f"Missing {CONFIG_PATH}")
    if not DB_PATH.exists():
        problems.append(f"DB missing: {DB_PATH} (run `sentinel db init`)")
    try:
        load_settings()
        console.print("[green]✓ config.yaml parses[/green]")
    except Exception as e:
        problems.append(f"config.yaml parse failed: {e}")

    env_missing: dict[str, list[str]] = {}
    for cmd, keys in {
        "sync": ["CANVAS_API_URL", "CANVAS_API_TOKEN"],
        "twilio": ["TWILIO_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM", "MY_PHONE"],
        "pushover": ["PUSHOVER_USER_KEY", "PUSHOVER_APP_TOKEN"],
        "syllabus (phase 2)": ["ANTHROPIC_API_KEY"],
    }.items():
        try:
            require_env(*keys)
            console.print(f"[green]✓ {cmd} secrets ok[/green]")
        except MissingEnvError as e:
            env_missing[cmd] = keys
            console.print(f"[yellow]⚠ {cmd}: {e}[/yellow]")

    if problems:
        console.print("[red]" + "\n".join(problems) + "[/red]")
        raise typer.Exit(code=1)


# ---------- commitments ----------


@commit_app.command("add")
def commit_add(
    title: str = typer.Option(..., "--title", "-t"),
    kind: str = typer.Option(..., "--kind", "-k", help="class|work|prayer|other"),
    start: str = typer.Option(..., "--start", "-s", help="Local start, e.g. '2026-04-28 18:00'"),
    duration: int = typer.Option(..., "--duration", "-d", help="Minutes."),
    rrule: str = typer.Option(None, "--rrule", "-r", help="RFC5545 RRULE, e.g. 'FREQ=WEEKLY;BYDAY=TU,TH;UNTIL=20260801T000000Z'"),
    location: str = typer.Option(None, "--location", "-l"),
    notes: str = typer.Option(None, "--notes", "-n"),
) -> None:
    """Add a recurring or one-off commitment."""

    settings = load_settings()
    try:
        dt = datetime.strptime(start, "%Y-%m-%d %H:%M")
    except ValueError as e:
        console.print(f"[red]Bad --start: {e}. Use 'YYYY-MM-DD HH:MM'.[/red]")
        raise typer.Exit(code=1) from e
    with session_scope() as s:
        c = commit_store.add(
            s,
            title=title,
            kind=kind,
            dtstart_local=dt,
            duration_minutes=duration,
            tz=settings.timezone,
            rrule=rrule,
            location=location,
            notes=notes,
        )
    console.print(f"[green]Added commitment #{c.id}: {c.title}[/green]")


@commit_app.command("list")
def commit_list(active_only: bool = typer.Option(True, "--active/--all")) -> None:

    settings = load_settings()
    with session_scope() as s:
        rows = commit_store.list_all(s, active_only=active_only)
        if not rows:
            console.print("[dim]No commitments.[/dim]")
            return
        table = Table(title="Commitments")
        table.add_column("ID", justify="right")
        table.add_column("Title", style="bold")
        table.add_column("Kind")
        table.add_column("Start")
        table.add_column("Dur (m)", justify="right")
        table.add_column("RRULE", overflow="fold")
        table.add_column("Active")
        for c in rows:
            when = c.dtstart.astimezone(settings.timezone).strftime("%Y-%m-%d %H:%M")
            table.add_row(
                str(c.id), c.title, c.kind, when, str(c.duration_minutes),
                c.rrule or "—", "Y" if c.active else "n",
            )
        console.print(table)


@commit_app.command("rm")
def commit_rm(commitment_id: int) -> None:

    with session_scope() as s:
        ok = commit_store.remove(s, commitment_id)
    if not ok:
        console.print(f"[red]No commitment with id {commitment_id}.[/red]")
        raise typer.Exit(code=1)
    console.print(f"[green]Deleted commitment #{commitment_id}.[/green]")


@commit_app.command("disable")
def commit_disable(commitment_id: int) -> None:

    with session_scope() as s:
        ok = commit_store.deactivate(s, commitment_id)
    if not ok:
        console.print(f"[red]No commitment with id {commitment_id}.[/red]")
        raise typer.Exit(code=1)
    console.print(f"[green]Deactivated #{commitment_id}.[/green]")


# ---------- prayers ----------


@prayer_app.command("refresh")
def prayers_refresh(days: int = typer.Option(None, help="Override fetch_days_ahead.")) -> None:
    """Fetch + cache prayer times from Aladhan, then (re)generate reminders."""

    settings = load_settings()
    if not settings.prayer.enabled:
        console.print("[yellow]Prayer module disabled in config.yaml.[/yellow]")
        return
    with session_scope() as s:
        touched = prayer_times.fetch_range(s, settings=settings, days=days)
    with session_scope() as s:
        n = prayer_rem.generate_for_all_upcoming(s, settings=settings, hours=72)
    console.print(f"[green]Cached {touched} prayer rows; scheduled {n} reminders.[/green]")


@prayer_app.command("today")
def prayers_today() -> None:

    settings = load_settings()
    tz = settings.timezone
    today_local = datetime.now(tz).date()
    with session_scope() as s:
        rows = list(
            s.scalars(
                select(PrayerTime)
                .where(PrayerTime.date_local == today_local)
                .order_by(PrayerTime.at.asc())
            )
        )
    if not rows:
        console.print("[yellow]No prayer times cached for today. Run `sentinel prayers refresh`.[/yellow]")
        return
    table = Table(title=f"Prayers — {today_local}")
    table.add_column("Name", style="bold")
    table.add_column("Local")
    table.add_column("Prayed")
    for p in rows:
        local = p.at.astimezone(tz).strftime("%-I:%M%p").lower()
        prayed = "✓" if p.prayed_at else "—"
        table.add_row(p.name.capitalize(), local, prayed)
    console.print(table)


# ---------- syllabus ----------


@app.command("ingest-syllabus")
def ingest_syllabus(path: str = typer.Argument(..., help="Path to syllabus PDF.")) -> None:
    """Parse a syllabus PDF and merge items into the DB. Canvas wins on date conflicts."""
    from pathlib import Path


    p = Path(path).expanduser().resolve()
    if not p.exists():
        console.print(f"[red]File not found: {p}[/red]")
        raise typer.Exit(code=1)
    try:
        with session_scope() as s:
            res = syllabus_ingest.ingest_pdf(s, p)
    except MissingEnvError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=2) from e
    course = res.course.code if res.course else "?"
    console.print(
        f"[green][{course}] parsed={res.parsed_total} added={res.added} "
        f"conflicts={res.conflicts}[/green]"
    )
    if res.conflicts:
        console.print("[yellow]Run `sentinel list parse-log` to review conflicts.[/yellow]")


@list_app.command("parse-log")
def list_parse_log(limit: int = 20) -> None:

    settings = load_settings()
    with session_scope() as s:
        rows = list(
            s.scalars(
                select(ParseLog).order_by(ParseLog.created_at.desc()).limit(limit)
            )
        )
    if not rows:
        console.print("[dim]No parse log entries.[/dim]")
        return
    table = Table(title="Parse log")
    table.add_column("When")
    table.add_column("Kind")
    table.add_column("Message", overflow="fold")
    for r in rows:
        when = r.created_at.astimezone(settings.timezone).strftime("%m-%d %H:%M")
        table.add_row(when, r.kind, r.message)
    console.print(table)


# ---------- study ----------


@study_app.command("plan")
def study_plan() -> None:
    """Re-plan study blocks for the rolling horizon."""

    with session_scope() as s:
        n = study_planner.plan(s)
    console.print(f"[green]Planned {n} study block(s).[/green]")


@study_app.command("list")
def study_list(days: int = typer.Option(7, "--days", "-d")) -> None:

    settings = load_settings()
    now = datetime.now(UTC)
    horizon = now + timedelta(days=days)
    with session_scope() as s:
        rows = list(
            s.scalars(
                select(StudyBlock)
                .where(StudyBlock.start_at >= now, StudyBlock.start_at <= horizon)
                .order_by(StudyBlock.start_at.asc())
            )
        )
    if not rows:
        console.print("[dim]No planned study blocks. Run `sentinel study plan`.[/dim]")
        return
    table = Table(title=f"Study blocks (next {days}d)")
    table.add_column("ID", justify="right")
    table.add_column("When")
    table.add_column("Mins", justify="right")
    table.add_column("Title", overflow="fold")
    table.add_column("Status")
    for b in rows:
        when = b.start_at.astimezone(settings.timezone).strftime("%a %b %-d %-I:%M%p")
        mins = int((b.end_at - b.start_at).total_seconds() // 60)
        table.add_row(str(b.id), when, str(mins), b.title, b.status)
    console.print(table)


@study_app.command("done")
def study_done(block_id: int) -> None:

    with session_scope() as s:
        b = s.get(StudyBlock, block_id)
        if b is None:
            console.print(f"[red]No study block #{block_id}.[/red]")
            raise typer.Exit(code=1)
        b.status = "done"
        s.commit()
    console.print(f"[green]Marked #{block_id} done.[/green]")


@study_app.command("skip")
def study_skip(block_id: int) -> None:

    with session_scope() as s:
        b = s.get(StudyBlock, block_id)
        if b is None:
            console.print(f"[red]No study block #{block_id}.[/red]")
            raise typer.Exit(code=1)
        b.status = "skipped"
        s.commit()
    console.print(f"[yellow]Skipped #{block_id}.[/yellow]")


if __name__ == "__main__":
    app()
