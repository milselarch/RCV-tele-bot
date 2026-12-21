"""Tests for poll creation and poll viewing."""

from __future__ import annotations

import datetime
import unittest

from database import Polls, PollOptions, PollVoters, UsernameWhitelist
from database import api as _api
from helpers import constants
from test_telegram_server.updates import FakeChat
from unittests.base import BotTestCase
from helpers.commands import Command


class TestPollCreation(BotTestCase):
    def test_create_group_poll_one_shot_with_username_voters(self):
        creator = self.user(30_000, "creator")
        poll_id, response = self.create_poll(
            creator=creator,
            voters=["@alice", "@bobby"],
            question="Favourite fruit",
            options=["Apple", "Banana", "Cherry"],
        )

        self.assertIn(f"Poll #{poll_id}", response.texts[0])
        self.assertIn("Favourite fruit", response.texts[0])
        self.assertIn("1. Apple", response.texts[0])
        self.assertIn(f"Poll #{poll_id} created", response.last_text)

        poll = Polls.get_by_id(poll_id)
        self.assertEqual("Favourite fruit", poll.desc)
        self.assertTrue(poll.open_registration)
        self.assertEqual(2, poll.num_voters)
        self.assertEqual(
            ["Apple", "Banana", "Cherry"],
            [
                option.option_name
                for option in PollOptions.select()
                .where(PollOptions.poll == poll_id)
                .order_by(PollOptions.option_number)
            ],
        )
        whitelisted = {
            entry.username
            for entry in UsernameWhitelist.select().where(
                UsernameWhitelist.poll == poll_id
            )
        }
        self.assertEqual({"alice", "bobby"}, whitelisted)

    def test_create_group_poll_with_user_id_voters(self):
        creator = self.user(30_001, "creator")
        poll_id, _ = self.create_poll(
            creator=creator,
            voters=["#30002", "#30003"],
            question="Best colour",
            options=["Red", "Blue"],
        )
        voters = PollVoters.select().where(PollVoters.poll == poll_id)
        self.assertEqual(2, len(voters))
        self.assertEqual(
            {30002, 30003},
            {voter.user.tele_id for voter in voters},
        )

    def test_create_private_poll(self):
        creator = self.user(30_004, "creator")
        poll_id, response = self.create_private_poll(
            creator=creator,
            voters=["@alice", "@bobby"],
        )
        poll = Polls.get_by_id(poll_id)
        self.assertFalse(poll.open_registration)
        self.assertIn(f"Poll #{poll_id}", response.texts[0])

    def test_group_poll_created_in_group_chat_is_auto_whitelisted(self):
        from database import ChatWhitelist

        creator = self.user(30_005, "creator")
        group = self.group()
        poll_id, _ = self.create_poll(
            creator=creator,
            chat=group,
            question="Group question",
            options=["A option", "B option"],
        )
        self.assertTrue(ChatWhitelist.is_whitelisted(poll_id, group.id))

    def test_create_poll_without_newline_is_rejected(self):
        creator = self.user(30_006, "creator")
        response = self.h.command(
            f"/{Command.CREATE_GROUP_POLL} @alice",
            user=creator,
        )
        self.assert_text_contains(response, "poll creation format wrong")

    def test_private_poll_without_voters_is_rejected(self):
        creator = self.user(30_007, "creator")
        response = self.h.send(
            f"/{Command.CREATE_PRIVATE_POLL}\n"
            "Question\nOption one\nOption two",
            user=creator,
        )
        self.assert_text_contains(response, "poll voters not specified!")

    def test_poll_with_too_few_options_is_rejected(self):
        creator = self.user(30_008, "creator")
        response = self.h.send(
            f"/{Command.CREATE_GROUP_POLL} @alice:\nQuestion\nOnly one option",
            user=creator,
        )
        self.assert_text_contains(response, "Poll requires at least 2 options")

    def test_poll_with_short_username_is_rejected(self):
        creator = self.user(30_009, "creator")
        response = self.h.send(
            f"/{Command.CREATE_GROUP_POLL} @bob:\n"
            "Question\nA option\nB option",
            user=creator,
        )
        self.assert_text_contains(response, "username too short: bob")

    def test_poll_with_invalid_user_id_is_rejected(self):
        creator = self.user(30_010, "creator")
        response = self.h.send(
            f"/{Command.CREATE_GROUP_POLL} #notanid:\n"
            "Question\nA option\nB option",
            user=creator,
        )
        self.assert_text_contains(response, "Invalid poll user id")

    def test_poll_with_duplicate_voter_ids_is_rejected(self):
        creator = self.user(30_011, "creator")
        response = self.h.send(
            f"/{Command.CREATE_GROUP_POLL} #30012 #30012:\n"
            "Question\nA option\nB option",
            user=creator,
        )
        self.assert_text_contains(response, "Duplicate user ids found")

    def test_poll_question_too_long_is_rejected(self):
        creator = self.user(30_013, "creator")
        question = "q" * (constants.MAX_POLL_QUESTION_LENGTH + 1)
        response = self.h.send(
            f"/{Command.CREATE_GROUP_POLL} @alice:\n"
            f"{question}\nA option\nB option",
            user=creator,
        )
        self.assert_text_contains(response, "Poll question character limit")

    def test_poll_option_too_long_is_rejected(self):
        creator = self.user(30_014, "creator")
        option = "o" * (constants.POLL_OPTION_MAX_LENGTH + 1)
        response = self.h.send(
            f"/{Command.CREATE_GROUP_POLL} @alice:\n"
            f"Question\n{option}\nB option",
            user=creator,
        )
        self.assert_text_contains(response, "Poll option character limit")

    def test_poll_with_too_many_options_is_rejected(self):
        creator = self.user(30_015, "creator")
        options = [
            f"Option {index}"
            for index in range(constants.POLL_MAX_OPTIONS + 1)
        ]
        response = self.h.send(
            self.build_poll_text(
                f"/{Command.CREATE_GROUP_POLL}",
                "Question",
                options,
                ["@alice"],
            ),
            user=creator,
        )
        self.assert_text_contains(response, "Poll can have at most")

    def test_poll_with_too_many_initial_voters_is_rejected(self):
        creator = self.user(30_016, "creator")
        voters = [f"@voter{index:02d}" for index in range(21)]
        response = self.h.send(
            self.build_poll_text(
                f"/{Command.CREATE_GROUP_POLL}",
                "Question",
                ["A option", "B option"],
                voters,
            ),
            user=creator,
        )
        self.assert_text_contains(response, "Whitelisted voters exceeds limit")

    def test_poll_creation_limit(self):
        from database import Users

        creator = self.user(30_017, "creator")
        self.h.command(f"/{Command.START}", user=creator)
        db_user = Users.get(Users.tele_id == creator.id)
        for index in range(10):
            _api.polls.poll_create(
                f"Seed poll {index}",
                db_user.get_user_id(),
                datetime.datetime.now() + datetime.timedelta(days=1),
                num_voters=0,
                max_voters=20,
            )
        response = self.h.send(
            self.build_poll_text(
                f"/{Command.CREATE_GROUP_POLL}",
                "Question",
                ["A option", "B option"],
                ["@alice"],
            ),
            user=creator,
        )
        self.assert_text_contains(response, "Poll creation limit reached")

    # ------------------------------------------------------------------ #
    # interactive creation
    # ------------------------------------------------------------------ #
    def test_interactive_group_poll_creation(self):
        creator = self.user(30_020, "creator")
        response = self.h.command(
            f"/{Command.CREATE_GROUP_POLL}", user=creator
        )
        self.assert_ok(response)
        self.assertIn("Enter the title / question", response.last_text)

        response = self.h.send("Interactive question", user=creator)
        self.assert_text_contains(response, "Enter poll option #1:")

        response = self.h.send("First option", user=creator)
        self.assert_text_contains(response, "Enter poll option #2:")

        response = self.h.send("Second option", user=creator)
        self.assert_text_contains(response, "Enter poll option #3")

        response = self.h.send("Third option", user=creator)
        self.assert_text_contains(response, "Enter poll option #4")

        response = self.h.command(f"/{Command.DONE}", user=creator)
        self.assert_ok(response)
        self.assertTrue(any("Poll #" in text for text in response.texts))
        self.assertIn("created", response.last_text)

        poll = Polls.select().order_by(Polls.id.desc()).get()
        self.assertEqual("Interactive question", poll.desc)
        self.assertTrue(poll.open_registration)
        options = [
            option.option_name
            for option in PollOptions.select()
            .where(PollOptions.poll == poll.id)
            .order_by(PollOptions.option_number)
        ]
        self.assertEqual(
            ["First option", "Second option", "Third option"], options
        )

    def test_interactive_private_poll_creation(self):
        creator = self.user(30_021, "creator")
        self.h.command(f"/{Command.CREATE_PRIVATE_POLL}", user=creator)
        self.h.send("Private question", user=creator)
        self.h.send("Private option A", user=creator)
        self.h.send("Private option B", user=creator)
        response = self.h.command(f"/{Command.DONE}", user=creator)
        self.assert_ok(response)
        poll = Polls.select().order_by(Polls.id.desc()).get()
        self.assertEqual("Private question", poll.desc)
        self.assertFalse(poll.open_registration)

    def test_interactive_creation_ignores_duplicate_option(self):
        creator = self.user(30_022, "creator")
        self.h.command(f"/{Command.CREATE_GROUP_POLL}", user=creator)
        self.h.send("Duplicate option question", user=creator)
        self.h.send("Same option", user=creator)
        # The interactive handler deliberately ignores add_option errors and
        # simply re-prompts for the next option.
        response = self.h.send("Same option", user=creator)
        self.assert_text_contains(response, "Enter poll option #2")
        self.h.send("Other option", user=creator)
        self.h.command(f"/{Command.DONE}", user=creator)

        poll = Polls.select().order_by(Polls.id.desc()).get()
        options = [
            option.option_name
            for option in PollOptions.select().where(
                PollOptions.poll == poll.id
            )
        ]
        self.assertEqual(["Same option", "Other option"], options)

    def test_interactive_creation_rejects_empty_question(self):
        creator = self.user(30_023, "creator")
        self.h.command(f"/{Command.CREATE_GROUP_POLL}", user=creator)
        response = self.h.send("   ", user=creator)
        self.assert_text_contains(response, "Question cannot be empty")


class TestPollViewing(BotTestCase):
    def test_view_poll_as_creator(self):
        creator = self.user(31_000, "creator")
        poll_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
            question="View this",
            options=["One", "Two"],
        )
        response = self.h.command(
            f"/{Command.VIEW_POLL} {poll_id}", user=creator
        )
        self.assert_ok(response)
        self.assertIn(f"Poll #{poll_id}", response.last_text)
        self.assertIn("View this", response.last_text)
        self.assertIn("1. One", response.last_text)
        self.assertIn("2. Two", response.last_text)

    def test_view_poll_private_chat_uses_webapp_keyboard(self):
        creator = self.user(31_001, "creator")
        poll_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
        )
        response = self.h.command(
            f"/{Command.VIEW_POLL} {poll_id}", user=creator
        )
        self.assert_ok(response)
        markup = response.last_message_call.params.get("reply_markup")
        self.assertIn("keyboard", markup)
        button = markup["keyboard"][0][0]
        self.assertIn("web_app", button)
        self.assertIn(f"Poll #{poll_id}", button["text"])

    def test_view_poll_group_chat_open_registration_uses_inline_buttons(self):
        creator = self.user(31_002, "creator")
        group = self.group()
        poll_id, _ = self.create_poll(
            creator=creator,
            chat=group,
            options=["A", "B", "C"],
        )
        response = self.h.command(
            f"/{Command.VIEW_POLL} {poll_id}", user=creator, chat=group
        )
        self.assert_ok(response)
        labels = [
            button["text"] for _, button in response.all_inline_buttons()
        ]
        self.assertIn("1", labels)
        self.assertIn("submit", labels)

    def test_view_poll_without_id(self):
        response = self.h.command(f"/{Command.VIEW_POLL}")
        self.assert_text_contains(response, "No poll id found")

    def test_view_poll_with_invalid_id(self):
        response = self.h.command(f"/{Command.VIEW_POLL} not_an_id")
        self.assert_text_contains(response, "invalid poll id")

    def test_view_poll_without_access(self):
        creator = self.user(31_003, "creator")
        stranger = self.user(31_004, "stranger")
        poll_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
        )
        response = self.h.command(
            f"/{Command.VIEW_POLL} {poll_id}", user=stranger
        )
        self.assert_text_contains(
            response, f"You have no access to poll {poll_id}"
        )

    def test_view_polls_when_none_exist(self):
        creator = self.user(31_005, "creator")
        response = self.h.command(f"/{Command.VIEW_POLLS}", user=creator)
        self.assert_text_contains(response, "No polls found")

    def test_view_polls_lists_only_owned_polls(self):
        creator = self.user(31_006, "creator")
        other = self.user(31_007, "other")
        first_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
            question="Creator poll one",
            options=["A", "B"],
        )
        second_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
            question="Creator poll two",
            options=["A", "B"],
        )
        other_id, _ = self.create_poll(
            creator=other,
            voters=["@alice"],
            question="Other poll",
            options=["A", "B"],
        )
        response = self.h.command(f"/{Command.VIEW_POLLS}", user=creator)
        self.assert_ok(response)
        self.assertIn(f"#{first_id}: Creator poll one", response.last_text)
        self.assertIn(f"#{second_id}: Creator poll two", response.last_text)
        self.assertNotIn(f"#{other_id}", response.last_text)


if __name__ == "__main__":
    unittest.main()
