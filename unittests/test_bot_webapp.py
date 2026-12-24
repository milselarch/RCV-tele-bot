"""Tests for the Telegram WebApp voting payload handler."""

from __future__ import annotations

import json
import time
import unittest

from database.api import users
from database.api import voters as voters_api
from poll_service import PollService
from test_telegram_server.updates import FakeChat
from unittests.base import BotTestCase


class TestWebAppVoting(BotTestCase):
    def make_group_poll(self):
        creator = self.user(80_000, "creator")
        group = self.group()
        poll_id, response = self.create_group_poll(
            creator=creator,
            chat=group,
            options=["A option", "B option", "C option"],
        )
        message_call = response.message_calls[0]
        message_id = int(message_call.result["message_id"])
        return creator, group, poll_id, message_id

    def user_db_id(self, user) -> int:
        return users.user_get_by_tele_id(user.id).get_user_id()

    def test_webapp_vote_rankings_and_registration(self):
        creator, group, poll_id, _ = self.make_group_poll()
        voter = self.user(80_001, "voter")
        response = self.h.web_app_data(
            {"poll_id": poll_id, "option_numbers": [2, 1]},
            user=voter,
            chat=group,
        )
        self.assert_ok(response)
        self.assertIn("Your rankings are:", response.texts[0])
        self.assertIn(f"{poll_id}: 2 > 1", response.texts[0])
        self.assertIn("vote has been registered", response.last_text)
        self.assertTrue(
            voters_api.poll_voter_is_voter(poll_id, self.user_db_id(voter))
        )

    def test_webapp_vote_with_special_value(self):
        creator, group, poll_id, _ = self.make_group_poll()
        voter = self.user(80_002, "voter")
        response = self.h.web_app_data(
            {"poll_id": poll_id, "option_numbers": [1, -1]},
            user=voter,
            chat=group,
        )
        self.assert_ok(response)
        self.assertIn("1 > withhold", response.texts[0])
        self.assertIn("vote has been registered", response.last_text)

    def test_webapp_invalid_payload(self):
        creator, group, poll_id, _ = self.make_group_poll()
        voter = self.user(80_003, "voter")
        response = self.h.web_app_data(
            {"option_numbers": [1]}, user=voter, chat=group
        )
        self.assert_text_contains(response, "Invalid payload")

    def test_webapp_unknown_poll(self):
        creator, group, poll_id, _ = self.make_group_poll()
        voter = self.user(80_004, "voter")
        response = self.h.web_app_data(
            {"poll_id": 999, "option_numbers": [1]},
            user=voter,
            chat=group,
        )
        self.assert_text_contains(response, "Poll 999 does not exist")

    def test_webapp_non_voter(self):
        creator, group, poll_id, _ = self.make_group_poll()
        other_group = self.group(-1_000_000_321)
        voter = self.user(80_005, "voter")
        response = self.h.web_app_data(
            {"poll_id": poll_id, "option_numbers": [1]},
            user=voter,
            chat=other_group,
        )
        self.assert_text_contains(
            response, f"You're not a voter of poll {poll_id}"
        )

    def test_webapp_vote_updates_referenced_poll_message(self):
        creator, group, poll_id, message_id = self.make_group_poll()
        voter = self.user(80_006, "voter")
        ref_info = f"{int(time.time())}:{poll_id}:{message_id}:{group.id}"
        ref_hash = PollService.sign_data_check_string(ref_info)
        response = self.h.web_app_data(
            {
                "poll_id": poll_id,
                "option_numbers": [1],
                "ref_info": ref_info,
                "ref_hash": ref_hash,
            },
            user=voter,
            chat=group,
        )
        self.assert_ok(response)
        self.assertIn("vote has been registered", response.texts[-1])
        self.assertTrue(
            any("1 / 1 voted" in text for text in response.edited_texts)
        )

    def test_webapp_vote_with_bad_ref_hash_does_not_update_message(self):
        creator, group, poll_id, message_id = self.make_group_poll()
        voter = self.user(80_007, "voter")
        ref_info = f"{int(time.time())}:{poll_id}:{message_id}:{group.id}"
        response = self.h.web_app_data(
            {
                "poll_id": poll_id,
                "option_numbers": [1],
                "ref_info": ref_info,
                "ref_hash": "not-a-valid-hash",
            },
            user=voter,
            chat=group,
        )
        self.assert_ok(response)
        self.assertIn("vote has been registered", response.last_text)
        self.assertEqual([], response.edited_texts)


if __name__ == "__main__":
    unittest.main()
