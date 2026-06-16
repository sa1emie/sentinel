"""Twilio inbound SMS webhook: code extraction + ack lookup."""

from __future__ import annotations

import pytest

from sentinel.web.main import _extract_code


@pytest.mark.parametrize(
    "body,expected",
    [
        ("ACK XK7", "XK7"),
        ("ack xk7", "XK7"),
        ("xk7", "XK7"),
        ("PRAY ABC", "ABC"),
        ("Y abc", "ABC"),
        ("done m9p", "M9P"),
        ("", None),
        ("hi", None),
    ],
)
def test_extract_code(body, expected):
    assert _extract_code(body) == expected
