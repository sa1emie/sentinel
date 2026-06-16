"""Pushover push-notification channel (direct HTTP, no extra dep)."""

from __future__ import annotations

import logging
import os

import requests

from sentinel.config import require_env
from sentinel.reminders.channels import ChannelError

logger = logging.getLogger(__name__)

PUSHOVER_URL = "https://api.pushover.net/1/messages.json"


class Pushover:
    name = "pushover"

    def __init__(self, *, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self._user: str | None = None
        self._token: str | None = None
        if not dry_run:
            env = require_env("PUSHOVER_USER_KEY", "PUSHOVER_APP_TOKEN")
            self._user = env["PUSHOVER_USER_KEY"]
            self._token = env["PUSHOVER_APP_TOKEN"]

    def send(self, *, message: str, priority: int = 0) -> str:
        if self.dry_run or os.getenv("SENTINEL_DRY_RUN") == "1":
            logger.info("[dry-run pushover p=%s] %s", priority, message)
            return "dryrun-pushover"
        payload = {
            "token": self._token,
            "user": self._user,
            "message": message,
            "priority": priority,
        }
        # Priority 2 requires retry + expire params per Pushover docs.
        if priority == 2:
            payload["retry"] = 60
            payload["expire"] = 3600
        try:
            r = requests.post(PUSHOVER_URL, data=payload, timeout=10)
            r.raise_for_status()
            data = r.json()
            if data.get("status") != 1:
                raise ChannelError(f"Pushover non-1 status: {data}")
            return str(data.get("request", ""))
        except requests.RequestException as e:
            raise ChannelError(f"Pushover send failed: {e}") from e
