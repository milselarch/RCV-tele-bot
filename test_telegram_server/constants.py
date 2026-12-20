"""Shared constants used by the fake Telegram Bot API test server.

This module deliberately imports nothing from the project under test so that
it can be used while bootstrapping the test environment (before the bot's
configuration loader has been imported).
"""

from __future__ import annotations

TEST_BOT_TOKEN = "123456:TEST-BOT-TOKEN"
TEST_BOT_USERNAME = "rcv_test_bot"
TEST_BOT_ID = 7_000_001

# The bot's admin-only commands compare the incoming Telegram user id against
# ``config.telegram.sudo_id``. The generated test configuration uses this id.
TEST_SUDO_TELE_ID = 900_000_001

TEST_WEBHOOK_URL = "https://example.test/webapp"

TEST_BOT_FIRST_NAME = "RCV Test Bot"


def bot_user_dict() -> dict:
    return {
        "id": TEST_BOT_ID,
        "is_bot": True,
        "first_name": TEST_BOT_FIRST_NAME,
        "username": TEST_BOT_USERNAME,
        "can_join_groups": True,
        "can_read_all_group_messages": False,
        "supports_inline_queries": False,
    }
