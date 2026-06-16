"""Twilio SMS channel."""

from __future__ import annotations

import logging
import os

from sentinel.config import require_env
from sentinel.reminders.channels import ChannelError

logger = logging.getLogger(__name__)


class TwilioSMS:
    name = "twilio"

    def __init__(self, *, dry_run: bool = False) -> None:
        self.dry_run = dry_run
        self._client = None
        self._from: str | None = None
        self._to: str | None = None
        if not dry_run:
            env = require_env("TWILIO_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM", "MY_PHONE")
            from twilio.rest import Client

            self._client = Client(env["TWILIO_SID"], env["TWILIO_AUTH_TOKEN"])
            self._from = env["TWILIO_FROM"]
            self._to = env["MY_PHONE"]

    def send(self, *, message: str, priority: int = 0) -> str:
        if self.dry_run or os.getenv("SENTINEL_DRY_RUN") == "1":
            logger.info("[dry-run twilio] %s", message)
            return "dryrun-twilio"
        assert self._client is not None
        try:
            msg = self._client.messages.create(body=message, from_=self._from, to=self._to)
            return msg.sid or ""
        except Exception as e:  # twilio raises many types; wrap them all
            raise ChannelError(f"Twilio send failed: {e}") from e
