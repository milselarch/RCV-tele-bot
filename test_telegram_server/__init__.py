"""Fake Telegram Bot API server and test harness for the RCV bot.

Modules
-------
``constants``
    Values shared by the fake server, generated config and tests.
``runtime``
    The only module that touches ``os``/``sys``/the filesystem.
``server``
    Threaded fake Bot API implementation that records outgoing calls.
``updates``
    Factories for incoming PTB ``Update`` objects.
``harness``
    Starts the real ``RankedChoiceBot`` against the fake server and a
    throw-away SQLite database.
"""

from __future__ import annotations

from test_telegram_server.constants import (
    TEST_BOT_TOKEN,
    TEST_BOT_USERNAME,
    TEST_SUDO_TELE_ID,
)

__all__ = [
    "TEST_BOT_TOKEN",
    "TEST_BOT_USERNAME",
    "TEST_SUDO_TELE_ID",
]
