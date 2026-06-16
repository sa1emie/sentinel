"""Configuration loader: merges .env (secrets) and config.yaml (behavior).

Loading is lazy and memoized via lru_cache so test fixtures can override the
env before first access. Commands call `require_env(*names)` to fail fast with
a clear error when a secret they need is missing, instead of blowing up mid-run.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import time
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "sentinel.db"
CONFIG_PATH = PROJECT_ROOT / "config.yaml"
ENV_PATH = PROJECT_ROOT / ".env"


@dataclass(frozen=True)
class ReminderConfig:
    offsets_hours: list[int]
    morning_of_hour: int
    tiers: dict[str, int]
    ack_code_length: int


@dataclass(frozen=True)
class QuietHours:
    start: time
    end: time

    def contains(self, t: time) -> bool:
        """True if `t` falls inside the quiet window. Handles overnight windows."""
        if self.start <= self.end:
            return self.start <= t < self.end
        return t >= self.start or t < self.end


@dataclass(frozen=True)
class ChannelRouting:
    tier_1: list[str]
    tier_2: list[str]
    tier_3: list[str]

    def for_tier(self, tier: int) -> list[str]:
        return {1: self.tier_1, 2: self.tier_2, 3: self.tier_3}.get(tier, self.tier_3)


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    model: str
    max_tokens: int


@dataclass(frozen=True)
class CanvasConfig:
    term_scope: str  # "future-only" | "all-active"


@dataclass(frozen=True)
class StudyBlockConfig:
    allow_weekend: bool
    default_hours_per_exam: int
    min_block_minutes: int
    max_block_minutes: int
    buffer_minutes: int
    exam_weight: float
    assignment_weight: float
    horizon_days: int
    daily_window_start: time
    daily_window_end: time


@dataclass(frozen=True)
class PrayerConfig:
    enabled: bool
    lat: float
    lon: float
    method: int
    madhab: int
    before_minutes: int
    after_minutes: int
    block_calendar: bool
    fetch_days_ahead: int


@dataclass(frozen=True)
class SelfMonitorConfig:
    canvas_sync_stale_hours: int
    health_check_time: time


@dataclass(frozen=True)
class Settings:
    timezone: ZoneInfo
    reminders: ReminderConfig
    channels: ChannelRouting
    quiet_hours: QuietHours
    llm: LLMConfig
    canvas: CanvasConfig
    study_blocks: StudyBlockConfig
    prayer: PrayerConfig
    self_monitor: SelfMonitorConfig
    dry_run: bool
    env: str


def _parse_time(raw: str) -> time:
    h, m = raw.split(":")
    return time(int(h), int(m))


@lru_cache(maxsize=1)
def load_settings() -> Settings:
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH)

    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    r = raw["reminders"]
    c = raw["channels"]
    q = raw["quiet_hours"]
    llm = raw["llm"]
    canvas = raw["canvas"]
    sb = raw["study_blocks"]
    pr = raw.get("prayer", {})
    sm = raw["self_monitor"]

    return Settings(
        timezone=ZoneInfo(raw["timezone"]),
        reminders=ReminderConfig(
            offsets_hours=list(r["offsets_hours"]),
            morning_of_hour=int(r["morning_of_hour"]),
            tiers={str(k): int(v) for k, v in r["tiers"].items()},
            ack_code_length=int(r["ack_code_length"]),
        ),
        channels=ChannelRouting(
            tier_1=list(c["tier_1"]),
            tier_2=list(c["tier_2"]),
            tier_3=list(c["tier_3"]),
        ),
        quiet_hours=QuietHours(start=_parse_time(q["start"]), end=_parse_time(q["end"])),
        llm=LLMConfig(
            provider=llm["provider"], model=llm["model"], max_tokens=int(llm["max_tokens"])
        ),
        canvas=CanvasConfig(term_scope=canvas["term_scope"]),
        study_blocks=StudyBlockConfig(
            allow_weekend=bool(sb["allow_weekend"]),
            default_hours_per_exam=int(sb["default_hours_per_exam"]),
            min_block_minutes=int(sb["min_block_minutes"]),
            max_block_minutes=int(sb["max_block_minutes"]),
            buffer_minutes=int(sb.get("buffer_minutes", 15)),
            exam_weight=float(sb.get("exam_weight", 3.0)),
            assignment_weight=float(sb.get("assignment_weight", 1.0)),
            horizon_days=int(sb.get("horizon_days", 14)),
            daily_window_start=_parse_time(sb.get("daily_window_start", "08:00")),
            daily_window_end=_parse_time(sb.get("daily_window_end", "22:00")),
        ),
        prayer=PrayerConfig(
            enabled=bool(pr.get("enabled", False)),
            lat=float(pr.get("lat", 0.0)),
            lon=float(pr.get("lon", 0.0)),
            method=int(pr.get("method", 2)),
            madhab=int(pr.get("madhab", 0)),
            before_minutes=int(pr.get("before_minutes", 15)),
            after_minutes=int(pr.get("after_minutes", 15)),
            block_calendar=bool(pr.get("block_calendar", True)),
            fetch_days_ahead=int(pr.get("fetch_days_ahead", 14)),
        ),
        self_monitor=SelfMonitorConfig(
            canvas_sync_stale_hours=int(sm["canvas_sync_stale_hours"]),
            health_check_time=_parse_time(sm["health_check_time"]),
        ),
        dry_run=os.getenv("SENTINEL_DRY_RUN", "0") == "1",
        env=os.getenv("SENTINEL_ENV", "dev"),
    )


class MissingEnvError(RuntimeError):
    """Raised when a command requires a secret that isn't set in .env."""


def require_env(*names: str) -> dict[str, str]:
    if not ENV_PATH.exists():
        # load_dotenv in load_settings may not have run yet if env-only path.
        pass
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH)
    missing: list[str] = []
    out: dict[str, str] = {}
    for n in names:
        v = os.getenv(n)
        if not v:
            missing.append(n)
        else:
            out[n] = v
    if missing:
        raise MissingEnvError(
            "Missing required environment variables: "
            + ", ".join(missing)
            + f". Set them in {ENV_PATH} (see .env.example)."
        )
    return out
