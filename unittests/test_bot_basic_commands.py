"""Tests for the bot's informational, start and fallback commands."""

from __future__ import annotations

import unittest

from helpers.commands import Command
from helpers import strings
from test_telegram_server.constants import TEST_SUDO_TELE_ID
from unittests.base import BotTestCase


class TestBasicCommands(BotTestCase):
    def test_start_sends_started_message_and_command_prompt(self):
        response = self.h.command(f"/{Command.START}")
        self.assert_ok(response)
        self.assertIn(strings.BOT_STARTED, response.texts)
        self.assertIn(strings.COMMANDS_PROMPT, response.texts)

    def test_start_with_invalid_params(self):
        response = self.h.command(f"/{Command.START} nope")
        self.assert_text_contains(response, "Invalid params")

    def test_start_with_unknown_get_param(self):
        response = self.h.command(f"/{Command.START} unknown=value")
        self.assert_text_contains(response, "Invalid params")

    def test_start_with_unsupported_known_get_param(self):
        response = self.h.command(f"/{Command.START} receipt=abc")
        self.assert_text_contains(response, "Invalid payment id")

    def test_start_vote_in_group_is_rejected(self):
        creator = self.user(20_000, "creator")
        group = self.group()
        response = self.h.command(
            f"/{Command.START} poll_id=1", user=creator, chat=group
        )
        self.assert_text_contains(response, "Can only vote with /start in DM")

    def test_start_vote_with_invalid_poll_id(self):
        user = self.user(20_001, "someone")
        response = self.h.command(
            f"/{Command.START} poll_id=not-a-number", user=user
        )
        self.assert_text_contains(response, "Invalid poll id")

    def test_user_details(self):
        user = self.user(20_002, "details_user")
        response = self.h.command(f"/{Command.USER_DETAILS}", user=user)
        self.assert_ok(response)
        self.assertIn(f"user id: {user.id}", response.last_text)
        self.assertIn(f"username: {user.username}", response.last_text)

    def test_chat_details_private(self):
        user = self.user(20_003, "chat_user")
        response = self.h.command(f"/{Command.CHAT_DETAILS}", user=user)
        self.assert_text_contains(response, f"chat id: {user.id}")

    def test_chat_details_group(self):
        user = self.user(20_004, "chat_user")
        group = self.group(-1_000_000_123)
        response = self.h.command(
            f"/{Command.CHAT_DETAILS}", user=user, chat=group
        )
        self.assert_text_contains(response, f"chat id: {group.id}")

    def test_about(self):
        response = self.h.command(f"/{Command.ABOUT}")
        self.assert_ok(response)
        self.assertIn("Version", response.last_text)
        self.assertIn("github.com/milselarch/RCV-tele-bot", response.last_text)

    def test_help(self):
        response = self.h.command(f"/{Command.HELP}")
        self.assert_ok(response)
        self.assertIn(f"/{Command.VOTE}", response.last_text)
        self.assertIn(f"/{Command.CREATE_GROUP_POLL}", response.last_text)

    def test_unknown_command_in_private_chat(self):
        user = self.user(20_005, "lost_user")
        response = self.h.command("/this_does_not_exist", user=user)
        self.assert_text_contains(response, "Command not found")

    def test_unknown_command_in_group_chat_is_ignored(self):
        user = self.user(20_006, "group_user")
        group = self.group()
        response = self.h.command(
            "/this_does_not_exist", user=user, chat=group
        )
        self.assert_ok(response)
        self.assertEqual([], response.texts)

    def test_done_without_context(self):
        response = self.h.command(f"/{Command.DONE}")
        self.assert_text_contains(response, strings.COMMANDS_PROMPT)

    def test_users_middleware_creates_and_updates_user(self):
        from database.api import users

        user = self.user(20_007, "first_name")
        self.h.command(f"/{Command.START}", user=user)

        db_user = users.user_get_by_tele_id(user.id)
        self.assertEqual("first_name", db_user.username)

        renamed = self.user(user.id, "new_name")
        self.h.command(f"/{Command.START}", user=renamed)
        db_user = users.user_get_by_tele_id(user.id)
        self.assertEqual("new_name", db_user.username)

    def test_sudo_user_can_reach_admin_commands(self):
        response = self.h.command(
            f"/{Command.LOOKUP_FROM_USERNAME_ADMIN} nobody",
            user=self.h.sudo_user,
        )
        self.assert_ok(response)
        self.assertNotIn("ACCESS DENIED", response.last_text)

    def test_non_sudo_user_gets_access_denied_for_admin_commands(self):
        response = self.h.command(
            f"/{Command.LOOKUP_FROM_USERNAME_ADMIN} nobody",
            user=self.user(20_008, "normal_user"),
        )
        self.assert_text_contains(response, "ACCESS DENIED")

    def test_multiline_command_without_command_entity_is_reprocessed(self):
        # When a user pastes the markdown poll template, Telegram may deliver
        # it as plain text rather than as a bot command. The catch-all handler
        # recognises the leading /create_poll and routes it to the command.
        creator = self.user(20_100, "creator")
        response = self.h.send(
            f"/{Command.CREATE_GROUP_POLL} @alice:\n"
            "Question\nA option\nB option",
            user=creator,
            entities=[],
        )
        self.assert_ok(response)
        self.assertTrue(any("Poll #" in text for text in response.texts))

    def test_plain_text_without_context_shows_commands_prompt(self):
        response = self.h.send("hello there", user=self.user(20_101, "user"))
        self.assert_text_contains(response, strings.COMMANDS_PROMPT)

    def test_poll_creation_done_before_question_is_rejected(self):
        creator = self.user(20_102, "creator")
        self.h.command(f"/{Command.CREATE_GROUP_POLL}", user=creator)
        response = self.h.command(f"/{Command.DONE}", user=creator)
        self.assert_text_contains(response, "Poll question cannot be empty")

    def test_poll_creation_done_with_too_few_options_is_rejected(self):
        creator = self.user(20_103, "creator")
        self.h.command(f"/{Command.CREATE_GROUP_POLL}", user=creator)
        self.h.send("Question first", user=creator)
        response = self.h.command(f"/{Command.DONE}", user=creator)
        self.assert_text_contains(
            response, "Poll must have at least 2 options"
        )

    def test_vote_done_without_rankings_is_rejected(self):
        creator = self.user(20_104, "creator")
        alice = self.user(20_105, "alice")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        self.h.command(f"/{Command.VOTE}", user=alice)
        self.h.send(str(poll_id), user=alice)
        response = self.h.command(f"/{Command.DONE}", user=alice)
        self.assert_text_contains(
            response, "At least one ranking must be provided"
        )


if __name__ == "__main__":
    unittest.main()
