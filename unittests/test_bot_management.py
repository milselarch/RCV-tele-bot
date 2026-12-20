"""Tests for poll/user management commands (edit, whitelist, delete...)."""

from __future__ import annotations

import datetime
import re
import time
import unittest

from database import (
    ChatWhitelist,
    Payments,
    PollOptions,
    Polls,
    PollVoters,
    Users,
    UsernameWhitelist,
)
from helpers import strings
from test_telegram_server.updates import FakeChat
from unittests.base import BotTestCase
from helpers.commands import Command


class TestEditPollTitle(BotTestCase):
    def test_edit_title_no_args_starts_context(self):
        creator = self.user(50_000, "creator")
        response = self.h.command(f"/{Command.EDIT_POLL_TITLE}", user=creator)
        self.assert_text_contains(
            response, "Enter the poll ID for the poll you want to edit"
        )

    def test_edit_title_poll_id_only_prompts_for_new_title(self):
        creator = self.user(50_001, "creator")
        poll_id, _ = self.create_poll(
            creator=creator, voters=["@alice"], question="Old title"
        )
        response = self.h.command(
            f"/{Command.EDIT_POLL_TITLE} {poll_id}", user=creator
        )
        self.assert_ok(response)
        self.assertIn("Existing poll title", response.last_text)
        self.assertIn("Old title", response.last_text)
        self.assertIn("Enter the new title", response.last_text)

    def test_edit_title_directly_with_new_title(self):
        creator = self.user(50_002, "creator")
        poll_id, _ = self.create_poll(
            creator=creator, voters=["@alice"], question="Old title"
        )
        response = self.h.command(
            f"/{Command.EDIT_POLL_TITLE} {poll_id} Brand new title",
            user=creator,
        )
        self.assert_text_contains(response, "poll title updated")
        self.assertEqual("Brand new title", Polls.get_by_id(poll_id).desc)

    def test_edit_title_non_creator(self):
        creator = self.user(50_003, "creator")
        stranger = self.user(50_004, "stranger")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.EDIT_POLL_TITLE} {poll_id} New title", user=stranger
        )
        self.assert_text_contains(
            response, "You're not the creator of this poll"
        )

    def test_edit_title_after_voting_started(self):
        creator = self.user(50_005, "creator")
        alice = self.user(50_006, "alice")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        self.vote(alice, poll_id, "1")
        response = self.h.command(
            f"/{Command.EDIT_POLL_TITLE} {poll_id} New title", user=creator
        )
        self.assert_text_contains(
            response, "Cannot edit poll title after voting has started"
        )

    def test_edit_title_interactive_context(self):
        creator = self.user(50_007, "creator")
        poll_id, _ = self.create_poll(
            creator=creator, voters=["@alice"], question="Old title"
        )
        self.h.command(f"/{Command.EDIT_POLL_TITLE}", user=creator)
        response = self.h.send(str(poll_id), user=creator)
        self.assertIn("Enter the new title", response.last_text)
        response = self.h.send("Context new title", user=creator)
        self.assert_text_contains(response, "poll title updated")
        self.assertEqual("Context new title", Polls.get_by_id(poll_id).desc)

    def test_done_in_edit_title_context(self):
        creator = self.user(50_008, "creator")
        self.h.command(f"/{Command.EDIT_POLL_TITLE}", user=creator)
        response = self.h.command(f"/{Command.DONE}", user=creator)
        self.assert_text_contains(response, "Please enter the new title")


class TestEditPollStrategy(BotTestCase):
    def test_strategy_invalid_format_no_args(self):
        response = self.h.command(f"/{Command.EDIT_POLL_STRATEGY}")
        self.assert_ok(response)
        self.assertIn("Input format is invalid", response.last_text)
        self.assertIn("Available elimination strategies", response.last_text)

    def test_strategy_invalid_poll_id(self):
        creator = self.user(51_000, "creator")
        response = self.h.command(
            f"/{Command.EDIT_POLL_STRATEGY} nope RankedPairs", user=creator
        )
        self.assert_text_contains(response, "Invalid poll id")

    def test_strategy_invalid_algorithm(self):
        creator = self.user(51_001, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.EDIT_POLL_STRATEGY} {poll_id} NotAStrategy",
            user=creator,
        )
        self.assert_text_contains(response, "Available elimination strategies")

    def test_strategy_update_by_name(self):
        creator = self.user(51_002, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.EDIT_POLL_STRATEGY} {poll_id} RankedPairs",
            user=creator,
        )
        self.assert_ok(response)
        self.assertIn(
            "Selected elimination strategy: RankedPairs", response.texts
        )
        self.assertIn("voting algorithm updated", response.last_text)
        poll = Polls.get_by_id(poll_id)
        self.assertEqual(2, poll.vote_algorithm)

    def test_strategy_update_by_number(self):
        creator = self.user(51_003, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        # The prompt is 1-indexed; 4 == CondorcetRankedPairs.
        response = self.h.command(
            f"/{Command.EDIT_POLL_STRATEGY} {poll_id} 4", user=creator
        )
        self.assert_ok(response)
        self.assertIn("CondorcetRankedPairs", response.texts[0])
        self.assertEqual(3, Polls.get_by_id(poll_id).vote_algorithm)

    def test_strategy_unchanged(self):
        creator = self.user(51_004, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.EDIT_POLL_STRATEGY} {poll_id} DowdallScoring",
            user=creator,
        )
        self.assert_text_contains(response, "already DowdallScoring")

    def test_strategy_non_creator(self):
        creator = self.user(51_005, "creator")
        stranger = self.user(51_006, "stranger")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.EDIT_POLL_STRATEGY} {poll_id} RankedPairs",
            user=stranger,
        )
        self.assert_text_contains(
            response, "You're not the creator of this poll"
        )

    def test_strategy_too_many_arguments(self):
        creator = self.user(51_007, "creator")
        response = self.h.command(
            f"/{Command.EDIT_POLL_STRATEGY} 1 RankedPairs extra", user=creator
        )
        self.assert_text_contains(response, "Input format is invalid")


class TestWhitelistUsername(BotTestCase):
    def test_whitelist_username_success(self):
        creator = self.user(52_000, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.WHITELIST_USERNAME} {poll_id} newbie", user=creator
        )
        self.assert_text_contains(response, "newbie has been whitelisted")
        self.assertTrue(
            UsernameWhitelist.build_from_fields(
                poll_id=poll_id, username="newbie"
            )
            .safe_get()
            .is_ok()
        )
        self.assertEqual(2, Polls.get_by_id(poll_id).num_voters)

    def test_whitelist_username_invalid_format(self):
        response = self.h.command(f"/{Command.WHITELIST_USERNAME} 1")
        self.assert_text_contains(response, "Input format is invalid")

    def test_whitelist_username_invalid_poll_id(self):
        response = self.h.command(f"/{Command.WHITELIST_USERNAME} nope alice")
        self.assert_text_contains(response, "Invalid poll id")

    def test_whitelist_username_non_creator(self):
        creator = self.user(52_001, "creator")
        stranger = self.user(52_002, "stranger")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.WHITELIST_USERNAME} {poll_id} newbie", user=stranger
        )
        self.assert_text_contains(
            response, "You're not the creator of this poll"
        )

    def test_whitelist_username_duplicate(self):
        creator = self.user(52_003, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.WHITELIST_USERNAME} {poll_id} alice", user=creator
        )
        self.assert_text_contains(response, "alice already whitelisted")

    def test_whitelist_username_at_voter_limit(self):
        creator = self.user(52_004, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        Polls.update(max_voters=1, num_voters=1).where(
            Polls.id == poll_id
        ).execute()
        response = self.h.command(
            f"/{Command.WHITELIST_USERNAME} {poll_id} newbie", user=creator
        )
        self.assert_text_contains(response, "Maximum number of voters reached")


class TestRegisterUserId(BotTestCase):
    def test_register_user_id_success(self):
        creator = self.user(53_000, "creator")
        target = self.user(53_001, "target")
        self.h.command(f"/{Command.START}", user=target)
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.REGISTER_USER_ID} {poll_id} {target.id}", user=creator
        )
        self.assert_ok(response)
        self.assertIn(f"User #{target.id} registered", response.last_text)
        target_db = Users.get(Users.tele_id == target.id)
        self.assertTrue(
            PollVoters.is_poll_voter(poll_id, target_db.get_user_id())
        )

    def test_register_user_id_invalid_format(self):
        response = self.h.command(f"/{Command.REGISTER_USER_ID} 1")
        self.assert_text_contains(response, "Format invalid")

    def test_register_user_id_unknown_user(self):
        creator = self.user(53_002, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.REGISTER_USER_ID} {poll_id} 999999", user=creator
        )
        self.assert_text_contains(
            response, "UNEXPECTED ERROR: USER DOES NOT EXIST"
        )

    def test_register_user_id_unknown_poll(self):
        target = self.user(53_003, "target")
        self.h.command(f"/{Command.START}", user=target)
        response = self.h.command(
            f"/{Command.REGISTER_USER_ID} 999 {target.id}", user=target
        )
        self.assert_text_contains(response, "poll 999 does not exist")

    def test_register_user_id_non_creator(self):
        creator = self.user(53_004, "creator")
        target = self.user(53_005, "target")
        stranger = self.user(53_006, "stranger")
        self.h.command(f"/{Command.START}", user=target)
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.REGISTER_USER_ID} {poll_id} {target.id}", user=stranger
        )
        self.assert_text_contains(
            response, "only poll creator is allowed to whitelist chats"
        )

    def test_register_user_id_already_registered(self):
        creator = self.user(53_007, "creator")
        target = self.user(53_008, "target")
        self.h.command(f"/{Command.START}", user=target)
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        self.h.command(
            f"/{Command.REGISTER_USER_ID} {poll_id} {target.id}", user=creator
        )
        response = self.h.command(
            f"/{Command.REGISTER_USER_ID} {poll_id} {target.id}", user=creator
        )
        self.assert_text_contains(response, "already registered")

    def test_register_user_id_voter_limit_reached(self):
        creator = self.user(53_009, "creator")
        target = self.user(53_010, "target")
        self.h.command(f"/{Command.START}", user=target)
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        Polls.update(max_voters=1, num_voters=1).where(
            Polls.id == poll_id
        ).execute()
        response = self.h.command(
            f"/{Command.REGISTER_USER_ID} {poll_id} {target.id}", user=creator
        )
        self.assert_text_contains(response, "Voter limit reached")


class TestWhitelistChatRegistration(BotTestCase):
    def test_whitelist_chat_success(self):
        creator = self.user(54_000, "creator")
        group = self.group()
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.WHITELIST_CHAT_REGISTRATION} {poll_id}",
            user=creator,
            chat=group,
        )
        self.assert_ok(response)
        self.assertIn(
            "Whitelisted chat for user self-registration", response.texts
        )
        self.assertIn(f"Poll #{poll_id}", response.last_text)
        self.assertTrue(ChatWhitelist.is_whitelisted(poll_id, group.id))

    def test_whitelist_chat_duplicate(self):
        creator = self.user(54_001, "creator")
        group = self.group()
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        self.h.command(
            f"/{Command.WHITELIST_CHAT_REGISTRATION} {poll_id}",
            user=creator,
            chat=group,
        )
        response = self.h.command(
            f"/{Command.WHITELIST_CHAT_REGISTRATION} {poll_id}",
            user=creator,
            chat=group,
        )
        self.assertIn("Chat has already been whitelisted", response.texts)

    def test_whitelist_chat_unknown_poll(self):
        creator = self.user(54_002, "creator")
        response = self.h.command(
            f"/{Command.WHITELIST_CHAT_REGISTRATION} 999", user=creator
        )
        self.assert_text_contains(response, "poll 999 does not exist")

    def test_whitelist_chat_without_poll_id(self):
        response = self.h.command(f"/{Command.WHITELIST_CHAT_REGISTRATION}")
        self.assert_text_contains(response, "No poll id found")

    def test_whitelist_chat_non_creator(self):
        creator = self.user(54_003, "creator")
        stranger = self.user(54_004, "stranger")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.WHITELIST_CHAT_REGISTRATION} {poll_id}",
            user=stranger,
            chat=self.group(),
        )
        self.assert_text_contains(
            response, "only poll creator is allowed to whitelist chats"
        )

    def test_blacklist_chat_success(self):
        creator = self.user(54_005, "creator")
        group = self.group()
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        self.h.command(
            f"/{Command.WHITELIST_CHAT_REGISTRATION} {poll_id}",
            user=creator,
            chat=group,
        )
        response = self.h.command(
            f"/{Command.BLACKLIST_CHAT_REGISTRATION} {poll_id}",
            user=creator,
            chat=group,
        )
        self.assert_text_contains(
            response, "Removed user self-registration chat whitelist"
        )
        self.assertFalse(ChatWhitelist.is_whitelisted(poll_id, group.id))

    def test_blacklist_chat_not_whitelisted(self):
        creator = self.user(54_006, "creator")
        group = self.group()
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.BLACKLIST_CHAT_REGISTRATION} {poll_id}",
            user=creator,
            chat=group,
        )
        self.assert_text_contains(
            response, "Chat was not whitelisted for user self-registration"
        )


class TestDeletePoll(BotTestCase):
    def test_delete_poll_without_id(self):
        creator = self.user(55_000, "creator")
        response = self.h.command(f"/{Command.DELETE_POLL}", user=creator)
        self.assert_text_contains(response, "no poll ID specified")

    def test_delete_poll_invalid_arguments(self):
        creator = self.user(55_001, "creator")
        response = self.h.command(f"/{Command.DELETE_POLL} abc", user=creator)
        self.assert_text_contains(response, "invalid command arguments")

    def test_delete_poll_not_found(self):
        creator = self.user(55_002, "creator")
        response = self.h.command(f"/{Command.DELETE_POLL} 999", user=creator)
        self.assert_text_contains(response, "poll #999 not found")

    def test_delete_poll_open_poll_requires_close(self):
        creator = self.user(55_003, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.DELETE_POLL} {poll_id}", user=creator
        )
        self.assert_text_contains(
            response, f"poll #{poll_id} must be closed first"
        )

    def test_delete_poll_closed_poll_asks_for_confirmation(self):
        creator = self.user(55_004, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        self.close_poll(creator, poll_id)
        response = self.h.command(
            f"/{Command.DELETE_POLL} {poll_id}", user=creator
        )
        self.assert_ok(response)
        self.assertIn(f"Confirm poll #{poll_id} deletion", response.last_text)
        labels = [
            button["text"] for _, button in response.all_inline_buttons()
        ]
        self.assertIn(f"Delete poll #{poll_id}", labels)

    def test_delete_poll_force(self):
        creator = self.user(55_005, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.DELETE_POLL} {poll_id} --force", user=creator
        )
        self.assert_text_contains(response, f"Poll #{poll_id}")
        self.assertIn("deleted", response.last_text)
        self.assertFalse(Polls.select().where(Polls.id == poll_id).exists())

    def test_delete_poll_force_em_dash(self):
        creator = self.user(55_006, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.DELETE_POLL} {poll_id} —force", user=creator
        )
        self.assert_text_contains(response, "deleted")
        self.assertFalse(Polls.select().where(Polls.id == poll_id).exists())

    def test_delete_poll_other_user_cannot_delete(self):
        creator = self.user(55_007, "creator")
        stranger = self.user(55_008, "stranger")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.DELETE_POLL} {poll_id} --force", user=stranger
        )
        self.assert_text_contains(response, f"poll #{poll_id} not found")
        self.assertTrue(Polls.select().where(Polls.id == poll_id).exists())


class TestDeleteAccount(BotTestCase):
    TOKEN_PATTERN = re.compile(
        rf"/{Command.DELETE_ACCOUNT} ([0-9A-F]+:[0-9A-F]+)"
    )

    def test_delete_account_without_token_returns_instructions(self):
        user = self.user(56_000, "deleter")
        response = self.h.command(f"/{Command.DELETE_ACCOUNT}", user=user)
        self.assert_ok(response)
        self.assertIn("Confirm account deletion", response.last_text)
        match = self.TOKEN_PATTERN.search(response.last_text)
        self.assertIsNotNone(match)

    def test_delete_account_invalid_token_format(self):
        user = self.user(56_001, "deleter")
        response = self.h.command(f"/{Command.DELETE_ACCOUNT} NOPE", user=user)
        self.assert_text_contains(response, "Invalid deletion token")

    def test_delete_account_expired_token(self):
        user = self.user(56_002, "deleter")
        old_stamp = int(time.time()) - 10_000
        token = f"{old_stamp:X}:ABCDEF"
        response = self.h.command(
            f"/{Command.DELETE_ACCOUNT} {token}", user=user
        )
        self.assert_text_contains(response, "Token expired")

    def test_delete_account_invalid_hash(self):
        user = self.user(56_003, "deleter")
        self.h.command(f"/{Command.START}", user=user)
        token = f"{int(time.time()):X}:ABCDEF"
        response = self.h.command(
            f"/{Command.DELETE_ACCOUNT} {token}", user=user
        )
        self.assert_text_contains(response, "Invalid token")

    def test_delete_account_success_marks_user_deleted(self):
        user = self.user(56_004, "deleter")
        response = self.h.command(f"/{Command.DELETE_ACCOUNT}", user=user)
        token = self.TOKEN_PATTERN.search(response.last_text).group(1)
        response = self.h.command(
            f"/{Command.DELETE_ACCOUNT} {token}", user=user
        )
        self.assert_text_contains(response, "Account deleted successfully")
        db_user = Users.get(Users.tele_id == user.id)
        self.assertIsNotNone(db_user.deleted_at)

    def test_deleted_user_cannot_interact(self):
        user = self.user(56_005, "deleter")
        response = self.h.command(f"/{Command.DELETE_ACCOUNT}", user=user)
        token = self.TOKEN_PATTERN.search(response.last_text).group(1)
        self.h.command(f"/{Command.DELETE_ACCOUNT} {token}", user=user)
        response = self.h.command(f"/{Command.START}", user=user)
        self.assert_ok(response)
        self.assertIn("Account has been deleted", response.texts)


if __name__ == "__main__":
    unittest.main()
