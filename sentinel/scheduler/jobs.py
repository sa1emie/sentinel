"""APScheduler wiring.

Jobs are keyed by stable ids (`dispatch_reminders`, `canvas_sync`, `health_check`)
so re-adding on startup via `replace_existing=True` keeps the jobstore clean.
Each job opens its own DB session — never share sessions across jobs.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.blocking import BlockingScheduler

from sentinel.canvas import sync as canvas_sync
from sentinel.config import load_settings
from sentinel.db.session import DB_URL, session_scope
from sentinel.prayer import times as prayer_times
from sentinel.reminders import copy as reminder_copy
from sentinel.reminders import engine as reminder_engine
from sentinel.reminders import prayer as prayer_reminders
from sentinel.reminders.channels.pushover import Pushover
from sentinel.reminders.channels.twilio_sms import TwilioSMS
from sentinel.schedule import study as study_planner

logger = logging.getLogger(__name__)


# ---------- job callables ----------


def dispatch_reminders_job() -> None:
    with session_scope() as s:
        result = reminder_engine.dispatch_due_reminders(s)
    if result["sent"] or result["errored"]:
        logger.info("dispatch: %s", result)


def canvas_sync_job() -> None:
    try:
        with session_scope() as s:
            counts = canvas_sync.sync_all(s)
        with session_scope() as s:
            reminder_engine.generate_for_all_pending_assignments(s)
        logger.info("canvas sync: +%d ~%d", counts.added, counts.updated)
    except Exception as e:
        logger.error("canvas sync job failed: %s", e)


def prayer_refresh_job() -> None:
    """Daily: refresh prayer-time cache + (re)generate prayer reminders."""
    settings = load_settings()
    if not settings.prayer.enabled:
        return
    try:
        with session_scope() as s:
            touched = prayer_times.fetch_range(s, settings=settings)
        with session_scope() as s:
            n = prayer_reminders.generate_for_all_upcoming(s, settings=settings, hours=72)
        logger.info("prayer refresh: cache touched=%d, reminders scheduled=%d", touched, n)
    except Exception as e:
        logger.error("prayer refresh failed: %s", e)


def study_plan_job() -> None:
    """Daily: re-plan study blocks for the rolling horizon."""
    try:
        with session_scope() as s:
            n = study_planner.plan(s)
        logger.info("study plan: %d block(s) created", n)
    except Exception as e:
        logger.error("study plan failed: %s", e)


def health_check_job() -> None:
    """If Canvas sync is stale, send SMS + push alerts."""
    settings = load_settings()
    stale_hours = settings.self_monitor.canvas_sync_stale_hours
    with session_scope() as s:
        last = canvas_sync.last_success(s)
    last_finished = last.finished_at if last else None
    now = datetime.now(UTC)
    is_stale = last_finished is None or (now - last_finished).total_seconds() / 3600 >= stale_hours
    if not is_stale:
        logger.info("health check ok — last sync %s", last_finished)
        return

    msg = reminder_copy.render_health_alert(stale_hours, last_finished, settings.timezone)
    # Force-send on both channels. Tier-3-style: bypass quiet hours.
    try:
        Pushover(dry_run=settings.dry_run).send(message=msg, priority=1)
    except Exception as e:
        logger.error("health-check pushover failed: %s", e)
    try:
        TwilioSMS(dry_run=settings.dry_run).send(message=msg)
    except Exception as e:
        logger.error("health-check twilio failed: %s", e)


# ---------- scheduler factory ----------


def build_scheduler() -> BlockingScheduler:
    settings = load_settings()
    jobstores = {"default": SQLAlchemyJobStore(url=DB_URL)}
    scheduler = BlockingScheduler(jobstores=jobstores, timezone=settings.timezone)

    scheduler.add_job(
        dispatch_reminders_job,
        trigger="interval",
        seconds=60,
        id="dispatch_reminders",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        canvas_sync_job,
        trigger="interval",
        hours=4,
        id="canvas_sync",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        prayer_refresh_job,
        trigger="cron",
        hour=1,
        minute=0,
        id="prayer_refresh",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        study_plan_job,
        trigger="cron",
        hour=2,
        minute=0,
        id="study_plan",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    hc = settings.self_monitor.health_check_time
    scheduler.add_job(
        health_check_job,
        trigger="cron",
        hour=hc.hour,
        minute=hc.minute,
        id="health_check",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    return scheduler


def run_blocking() -> None:
    scheduler = build_scheduler()
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown()
