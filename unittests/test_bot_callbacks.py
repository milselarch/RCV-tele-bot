"""Tests for inline keyboard callbacks and DM voting interactions."""

from __future__ import annotations

import json
import time
import unittest

from database import Polls, PollVoters, VoteRankings
from helpers.commands import Command
from poll_service import CallbackCommands
from test_telegram_server.updates import FakeChat
from test_telegram_server.updates import callback_data
from unittests.base import BotTestCase


class CallbackTestCase(BotTestCase):
    def make_group_poll(self, creator=None, options=("A option", "B option")):
        creator = creator or self.user(40_000, "creator")
        group = self.group()
        poll_id, response = self.create_group_poll(
            creator=creator,
            chat=group,
            options=options,
        )
        return creator, group, poll_id, response

    def callback_data(self, command: CallbackCommands, **kwargs):
        return callback_data(str(command), **kwargs)

    def message_id_of(self, response) -> int:
        call = response.message_calls[0]
        return int(call.result["message_id"])


class TestCallbackRouting(CallbackTestCase):
    def test_invalid_json_callback_data(self):
        response = self.h.callback("not json")
        self.assert_answer_contains(response, "Invalid callback data format")

    def test_missing_callback_command(self):
        response = self.h.callback(json.dumps({"poll_id": 1}))
        self.assert_answer_contains(response, "Callback command unknown")

    def test_unknown_callback_command(self):
        response = self.h.callback(json.dumps({"command": "NOPE"}))
        self.assert_answer_contains(response, "Invalid callback command")

    def test_add_vote_option_without_context_creates_context(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_001, "voter")
        response = self.h.press(poll_response, "1", user=voter, chat=group)
        self.assert_answer_contains(response, "Current vote: 1")

    def test_add_vote_option_duplicate(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_002, "voter")
        self.h.press(poll_response, "1", user=voter, chat=group)
        response = self.h.press(poll_response, "1", user=voter, chat=group)
        self.assert_answer_contains(response, "Duplicate vote rankings")

    def test_add_vote_option_for_closed_poll(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        self.close_poll(creator, poll_id, chat=group)
        voter = self.user(40_003, "voter")
        response = self.h.press(poll_response, "1", user=voter, chat=group)
        self.assert_answer_contains(response, "has been closed already")

    def test_add_vote_option_for_deleted_poll(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        Polls.delete().where(Polls.id == poll_id).execute()
        voter = self.user(40_004, "voter")
        response = self.h.press(poll_response, "1", user=voter, chat=group)
        self.assert_answer_contains(response, "has been deleted already")

    def test_add_vote_option_out_of_range(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_005, "voter")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.ADD_VOTE_OPTION,
                poll_id=poll_id,
                option=99,
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(
            response, "Please enter an option from 1 to"
        )

    def test_undo_vote_without_context(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_006, "voter")
        response = self.h.press(poll_response, "undo", user=voter, chat=group)
        self.assert_answer_contains(response, "Vote is empty")

    def test_undo_vote_removes_last_option(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_007, "voter")
        self.h.press(poll_response, "1", user=voter, chat=group)
        self.h.press(poll_response, "2", user=voter, chat=group)
        response = self.h.press(poll_response, "undo", user=voter, chat=group)
        self.assert_answer_contains(response, "Current vote: 1")

    def test_undo_last_option_clears_context(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_008, "voter")
        self.h.press(poll_response, "1", user=voter, chat=group)
        response = self.h.press(poll_response, "undo", user=voter, chat=group)
        self.assert_answer_contains(response, "Vote is now empty")

    def test_reset_vote_without_context(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_009, "voter")
        response = self.h.press(poll_response, "reset", user=voter, chat=group)
        self.assert_answer_contains(response, "Vote was empty")

    def test_reset_vote_clears_context(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_010, "voter")
        self.h.press(poll_response, "1", user=voter, chat=group)
        response = self.h.press(poll_response, "reset", user=voter, chat=group)
        self.assert_answer_contains(response, "Vote is now empty")

        response = self.h.press(poll_response, "view", user=voter, chat=group)
        self.assert_answer_contains(response, "Vote is empty")

    def test_view_vote_without_context(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_011, "voter")
        response = self.h.press(poll_response, "view", user=voter, chat=group)
        self.assert_answer_contains(response, "Vote is empty")

    def test_view_vote_with_context(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_012, "voter")
        self.h.press(poll_response, "1", user=voter, chat=group)
        self.h.press(poll_response, "2", user=voter, chat=group)
        response = self.h.press(poll_response, "view", user=voter, chat=group)
        self.assert_answer_contains(response, "Current vote: 1 > 2")

    def test_submit_vote_without_context(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_013, "voter")
        response = self.h.press(
            poll_response, "submit", user=voter, chat=group
        )
        self.assert_answer_contains(response, "Vote is empty")

    def test_submit_vote_success(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_014, "voter")
        self.h.press(poll_response, "2", user=voter, chat=group)
        self.h.press(poll_response, "1", user=voter, chat=group)
        response = self.h.press(
            poll_response, "submit", user=voter, chat=group
        )
        self.assert_answer_contains(response, "Vote Submitted")
        self.assert_ok(response)
        self.assertTrue(
            any(f"1 / 1 voted" in text for text in response.edited_texts)
        )

        poll = Polls.get_by_id(poll_id)
        self.assertEqual(1, poll.num_votes)
        self.assertTrue(
            PollVoters.is_poll_voter(poll_id, self._user_db_id(voter))
        )

    def test_submit_vote_twice_after_context_cleared(self):
        creator, group, poll_id, poll_response = self.make_group_poll()
        voter = self.user(40_015, "voter")
        self.h.press(poll_response, "1", user=voter, chat=group)
        self.h.press(poll_response, "submit", user=voter, chat=group)
        response = self.h.press(
            poll_response, "submit", user=voter, chat=group
        )
        self.assert_answer_contains(
            response, "Vote is empty (submitted already)"
        )

    def test_register_for_poll_from_unwhitelisted_chat(self):
        creator = self.user(40_016, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        other_group = self.group(-1_000_000_888)
        voter = self.user(40_017, "voter")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_FOR_POLL, poll_id=poll_id
            ),
            user=voter,
            chat=other_group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(
            response, "Not allowed to register from this chat"
        )

    def test_register_for_poll_from_whitelisted_chat(self):
        creator = self.user(40_018, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        voter = self.user(40_019, "voter")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_FOR_POLL, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(response, "Registered for poll")
        self.assert_ok(response)
        self.assertTrue(
            any("0 / 1 voted" in text for text in response.edited_texts)
        )
        self.assertTrue(
            PollVoters.is_poll_voter(poll_id, self._user_db_id(voter))
        )

    def test_register_for_poll_when_already_registered(self):
        creator = self.user(40_020, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        voter = self.user(40_021, "voter")
        first = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_FOR_POLL, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(first, "Registered for poll")
        second = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_FOR_POLL, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(second, "Already registered for poll")

    def _user_db_id(self, user) -> int:
        from database import Users

        return Users.get(Users.tele_id == user.id).get_user_id()

    def test_register_or_submit_already_registered_gets_dm(self):
        creator = self.user(42_016, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        voter = self.user(42_017, "voter")
        self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_FOR_POLL, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_OR_SUBMIT, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(response, "Registered already")
        dm_texts = [
            call.text
            for call in response.calls_of("sendMessage")
            if call.chat_id == voter.id
        ]
        self.assertIn("Bot started", dm_texts)

    def test_register_for_poll_voter_limit_reached(self):
        creator = self.user(40_022, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        Polls.update(max_voters=0).where(Polls.id == poll_id).execute()
        voter = self.user(40_023, "voter")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_FOR_POLL, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(response, "Voter limit reached")

    def test_register_for_poll_closed_poll(self):
        creator = self.user(40_024, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        self.close_poll(creator, poll_id, chat=group)
        voter = self.user(40_025, "voter")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_FOR_POLL, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(response, "has been closed already")

    def test_register_for_poll_invalid_subscription_tier(self):
        from database import Users

        creator = self.user(40_026, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        voter = self.user(40_027, "voter")
        # Create the user row first, then give it an invalid tier.
        self.h.command(f"/{Command.START}", user=voter)
        Users.update(subscription_tier=999).where(
            Users.tele_id == voter.id
        ).execute()
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_FOR_POLL, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(response, "Unexpected registration error")


class TestDeletePollCallback(CallbackTestCase):
    def test_delete_poll_callback_removes_poll(self):
        creator = self.user(41_000, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        self.close_poll(creator, poll_id)
        response = self.h.command(
            f"/{Command.DELETE_POLL} {poll_id}", user=creator
        )
        self.assert_ok(response)
        self.assertIn(f"Confirm poll #{poll_id} deletion", response.last_text)

        response = self.h.press(
            response, f"Delete poll #{poll_id}", user=creator
        )
        self.assert_answer_contains(response, f"Poll #{poll_id} deleted")
        self.assertIn(f"Poll #{poll_id}", response.last_edited_text)
        self.assertFalse(Polls.select().where(Polls.id == poll_id).exists())

    def test_delete_poll_callback_expired(self):
        import time

        creator = self.user(41_001, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        self.close_poll(creator, poll_id)
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.DELETE_POLL,
                poll_id=poll_id,
                stamp=int(time.time()) - 10_000,
            ),
            user=creator,
        )
        self.assert_answer_contains(response, "Delete button has expired")

    def test_delete_poll_callback_open_poll(self):
        creator = self.user(41_002, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.DELETE_POLL,
                poll_id=poll_id,
                stamp=int(time.time()),
            ),
            user=creator,
        )
        self.assert_answer_contains(response, "must be closed first")

    def test_delete_poll_callback_non_creator(self):
        creator = self.user(41_003, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        self.close_poll(creator, poll_id)
        stranger = self.user(41_004, "stranger")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.DELETE_POLL,
                poll_id=poll_id,
                stamp=int(time.time()),
            ),
            user=stranger,
        )
        self.assert_answer_contains(
            response, f"Poll #{poll_id} does not exist"
        )


class TestRegisterSubmitAndDirectChat(CallbackTestCase):
    def _poll_info_message_id(self, response) -> int:
        return self.message_id_of(response)

    def test_register_or_submit_with_existing_context_submits_vote(self):
        creator = self.user(42_000, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        voter = self.user(42_001, "voter")
        self.h.press(poll_response, "1", user=voter, chat=group)
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_OR_SUBMIT, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(response, "Vote Submitted")
        self.assertTrue(
            PollVoters.is_poll_voter(poll_id, self._user_db_id(voter))
        )

    def test_register_or_submit_new_user_gets_dm(self):
        creator = self.user(42_002, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        voter = self.user(42_003, "voter")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_OR_SUBMIT, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(response, "Registered for poll")
        self.assert_ok(response)
        # BOT_STARTED + poll info + option prompt, all to the voter's DM
        dm_texts = [
            call.text
            for call in response.calls_of("sendMessage")
            if call.chat_id == voter.id
        ]
        self.assertIn("Bot started", dm_texts)
        self.assertTrue(any("Poll #" in text for text in dm_texts))
        self.assertTrue(
            any("Enter the poll option" in text for text in dm_texts)
        )
        self.assertTrue(
            PollVoters.is_poll_voter(poll_id, self._user_db_id(voter))
        )

    def test_register_or_submit_unwhitelisted_chat(self):
        creator = self.user(42_004, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        other_group = self.group(-1_000_000_999)
        voter = self.user(42_005, "voter")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_OR_SUBMIT, poll_id=poll_id
            ),
            user=voter,
            chat=other_group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(
            response, "Not allowed to register from this chat"
        )

    def test_register_or_submit_closed_poll(self):
        creator = self.user(42_006, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        self.close_poll(creator, poll_id, chat=group)
        voter = self.user(42_007, "voter")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_OR_SUBMIT, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(response, "has been closed already")

    def test_register_or_submit_deleted_poll(self):
        creator = self.user(42_008, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        Polls.delete().where(Polls.id == poll_id).execute()
        voter = self.user(42_009, "voter")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_OR_SUBMIT, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(response, "has been deleted already")

    def test_register_or_submit_dm_failure(self):
        creator = self.user(42_010, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        voter = self.user(42_011, "voter")
        self.h.server.fail_next("sendMessage", "Forbidden: bot was blocked")
        response = self.h.callback(
            self.callback_data(
                CallbackCommands.REGISTER_OR_SUBMIT, poll_id=poll_id
            ),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(
            response, "start the bot to cast your vote"
        )

    def test_vote_via_dm_new_user_gets_dm_and_register(self):
        creator = self.user(42_012, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        voter = self.user(42_013, "voter")
        response = self.h.callback(
            self.callback_data(CallbackCommands.VOTE_VIA_DM, poll_id=poll_id),
            user=voter,
            chat=group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(response, "Registered for poll")
        self.assert_ok(response)
        dm_texts = [
            call.text
            for call in response.calls_of("sendMessage")
            if call.chat_id == voter.id
        ]
        self.assertIn("Bot started", dm_texts)
        self.assertTrue(any("Poll #" in text for text in dm_texts))
        self.assertTrue(
            PollVoters.is_poll_voter(poll_id, self._user_db_id(voter))
        )

    def test_vote_via_dm_unwhitelisted_chat(self):
        creator = self.user(42_014, "creator")
        group = self.group()
        poll_id, poll_response = self.create_group_poll(
            creator=creator, chat=group
        )
        other_group = self.group(-1_000_000_555)
        voter = self.user(42_015, "voter")
        response = self.h.callback(
            self.callback_data(CallbackCommands.VOTE_VIA_DM, poll_id=poll_id),
            user=voter,
            chat=other_group,
            message_id=self.message_id_of(poll_response),
        )
        self.assert_answer_contains(
            response, "Not allowed to register from this chat"
        )

    def _user_db_id(self, user) -> int:
        from database import Users

        return Users.get(Users.tele_id == user.id).get_user_id()


if __name__ == "__main__":
    unittest.main()
