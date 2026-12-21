"""Shared helpers for the bot's unit tests."""

from __future__ import annotations

import re
import unittest

from typing import Iterable, Optional, Sequence

from test_telegram_server.harness import BotResponse, BotTestHarness
from test_telegram_server.updates import FakeChat, FakeUser
from helpers.commands import Command

POLL_ID_PATTERN = re.compile(r"Poll #(\d+)")


class BotTestCase(unittest.TestCase):
    """Base class giving each test class a bot + fake Telegram server.

    Starting the application is comparatively expensive, so it is shared by
    all tests in a class. ``setUp`` resets the database, recorded API calls,
    cached locks and error state before every test, which gives each test the
    same isolation as a fresh harness while keeping the suite fast.
    """

    _harness: Optional[BotTestHarness] = None

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._harness = BotTestHarness().start()

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            if cls._harness is not None:
                cls._harness.stop()
        finally:
            cls._harness = None
            super().tearDownClass()

    def setUp(self) -> None:
        harness = self.__class__._harness
        if harness is None:
            harness = BotTestHarness().start()
            self.__class__._harness = harness
        harness.reset()
        self.h = harness

    # ------------------------------------------------------------------ #
    # fake telegram entities
    # ------------------------------------------------------------------ #
    @staticmethod
    def user(tele_id: int, username: Optional[str]) -> FakeUser:
        return FakeUser(
            id=tele_id, username=username, first_name=username or "User"
        )

    @staticmethod
    def group(chat_id: int = -1_000_000_001) -> FakeChat:
        return FakeChat.group(chat_id=chat_id)

    def private_chat(self, user: FakeUser) -> FakeChat:
        return FakeChat.private(user)

    # ------------------------------------------------------------------ #
    # assertions
    # ------------------------------------------------------------------ #
    def assert_ok(self, response: BotResponse) -> BotResponse:
        response.assert_no_errors()
        return response

    def assert_text_contains(
        self, response: BotResponse, needle: str
    ) -> BotResponse:
        self.assert_ok(response)
        self.assertIn(needle, response.last_text)
        return response

    def assert_text_equals(
        self, response: BotResponse, expected: str
    ) -> BotResponse:
        self.assert_ok(response)
        self.assertEqual(expected, response.last_text.strip())
        return response

    def assert_answer_contains(
        self, response: BotResponse, needle: str
    ) -> BotResponse:
        self.assert_ok(response)
        self.assertIn(needle, response.last_answer)
        return response

    # ------------------------------------------------------------------ #
    # poll helpers
    # ------------------------------------------------------------------ #
    @staticmethod
    def extract_poll_id(response: BotResponse, index: int = 0) -> int:
        matches = []
        for text in response.texts:
            matches.extend(POLL_ID_PATTERN.findall(text))
        if not matches:
            raise AssertionError(f"no poll id found in response: {response}")
        return int(matches[index])

    @staticmethod
    def build_poll_text(
        command: str,
        question: str,
        options: Sequence[str],
        voters: Sequence[str] = (),
    ) -> str:
        if voters:
            first_line = f"{command} {' '.join(voters)}:"
        else:
            first_line = command
        return "\n".join([first_line, question, *options])

    def create_poll(
        self,
        creator: FakeUser,
        voters: Sequence[str] = (),
        question: str = "Which option?",
        options: Sequence[str] = ("Option one", "Option two"),
        command: str = f"/{Command.CREATE_GROUP_POLL}",
        chat: Optional[FakeChat] = None,
    ) -> tuple[int, BotResponse]:
        target_chat = chat if chat is not None else self.private_chat(creator)
        response = self.h.send(
            self.build_poll_text(command, question, options, voters),
            user=creator,
            chat=target_chat,
        )
        self.assert_ok(response)
        return self.extract_poll_id(response), response

    def create_private_poll(
        self,
        creator: FakeUser,
        voters: Sequence[str] = (),
        question: str = "Which option?",
        options: Sequence[str] = ("Option one", "Option two"),
        chat: Optional[FakeChat] = None,
    ) -> tuple[int, BotResponse]:
        return self.create_poll(
            creator=creator,
            voters=voters,
            question=question,
            options=options,
            command=f"/{Command.CREATE_PRIVATE_POLL}",
            chat=chat,
        )

    def create_group_poll(
        self,
        creator: FakeUser,
        chat: FakeChat,
        question: str = "Which option?",
        options: Sequence[str] = ("Option one", "Option two"),
        voters: Sequence[str] = (),
    ) -> tuple[int, BotResponse]:
        return self.create_poll(
            creator=creator,
            voters=voters,
            question=question,
            options=options,
            command=f"/{Command.CREATE_GROUP_POLL}",
            chat=chat,
        )

    def vote(
        self,
        user: FakeUser,
        poll_id: int,
        ranking: str,
        chat: Optional[FakeChat] = None,
    ) -> BotResponse:
        return self.h.command(
            f"/{Command.VOTE} {poll_id}: {ranking}", user=user, chat=chat
        )

    def close_poll(
        self,
        creator: FakeUser,
        poll_id: int,
        chat: Optional[FakeChat] = None,
    ) -> BotResponse:
        return self.h.command(
            f"/{Command.CLOSE_POLL} {poll_id}", user=creator, chat=chat
        )

    # ------------------------------------------------------------------ #
    # common fixtures
    # ------------------------------------------------------------------ #
    def make_poll_with_voters(
        self,
        username_voters: bool = True,
        num_users: int = 2,
    ) -> tuple[FakeUser, list[FakeUser], int]:
        creator = self.user(10_000, "creator")
        voters = [
            self.user(10_001 + index, f"voter{index}")
            for index in range(num_users)
        ]
        if username_voters:
            voter_args = [f"@{voter.username}" for voter in voters]
        else:
            voter_args = [f"#{voter.id}" for voter in voters]
        poll_id, _ = self.create_poll(creator=creator, voters=voter_args)
        return creator, voters, poll_id


def flatten(items: Iterable[Iterable]) -> list:
    return [entry for group in items for entry in group]
