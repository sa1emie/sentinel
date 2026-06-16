"""Telegram bot channel.

Outbound: POST to the Bot API with the user's chat_id (resolved from
data/telegram_state.json on first inbound message). Inbound updates land
on the FastAPI webhook at /webhook/telegram.
"""

from __future__ import annotations

import json
import logging
import os

import requests

from sentinel.config import DATA_DIR, require_env
from sentinel.reminders.channels import ChannelError

logger = logging.getLogger(__name__)

STATE_PATH = DATA_DIR / "telegram_state.json"
SEND_URL = "https://api.telegram.org/bot{token}/sendMessage"


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {}
    try:
        return json.loads(STATE_PATH.read_text())
    except Exception:
        return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2))


def get_chat_id() -> str | None:
    return load_state().get("chat_id")


def set_chat_id(chat_id: int | str) -> None:
    state = load_state()
    state["chat_id"] = str(chat_id)
    save_state(state)


class Telegram:
    name = "telegram"

    def __init__(self, *, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self._token: str | None = None
        if not dry_run:
            env = require_env("TELEGRAM_BOT_TOKEN")
            self._token = env["TELEGRAM_BOT_TOKEN"]

    def send(self, *, message: str, priority: int = 0) -> str:
        if self.dry_run or os.getenv("SENTINEL_DRY_RUN") == "1":
            logger.info("[dry-run telegram p=%s] %s", priority, message)
            return "dryrun-telegram"
        chat_id = get_chat_id()
        if not chat_id:
            raise ChannelError(
                "No Telegram chat_id stored yet — message the bot once to register."
            )
        try:
            r = requests.post(
                SEND_URL.format(token=self._token),
                json={"chat_id": chat_id, "text": message},
                timeout=10,
            )
            r.raise_for_status()
            data = r.json()
            if not data.get("ok"):
                raise ChannelError(f"Telegram non-ok: {data}")
            return f"tg:{data['result']['message_id']}"
        except requests.RequestException as e:
            raise ChannelError(f"Telegram send failed: {e}") from e
