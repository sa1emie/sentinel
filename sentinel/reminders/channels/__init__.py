"""Outbound notification channels.

Channels expose `send(message, priority)` and return a receipt string (provider
message SID or a synthetic id in dry-run mode). Priority semantics follow
Pushover's 0=normal / 1=high / 2=emergency convention; Twilio ignores priority.
"""

from __future__ import annotations

from typing import Protocol


class Channel(Protocol):
    name: str

    def send(self, *, message: str, priority: int = 0) -> str: ...


class ChannelError(RuntimeError):
    """Wraps provider errors so the dispatcher can record them without crashing."""
