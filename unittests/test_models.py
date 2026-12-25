"""
DB-level tests for cleanup/pruning, account deletion and limits.
"""

from __future__ import annotations

import datetime
import logging
import unittest

from database import backend
from database.api import contexts as contexts_api
from database.api import misc, payments, polls, users, voters
from database.chat_context import (
    ChatContextStateTypes, MessageContextStateTypes
)
from database.subscription_tiers import SubscriptionTiers
from helpers import constants
from helpers.chat_contexts import PollCreationChatContext
from unittests.base import BotTestCase
from helpers.commands import Command


class TestSubscriptionTiers(unittest.TestCase):
    def test_max_voters(self):
        self.assertEqual(20, SubscriptionTiers.FREE.get_max_voters())
        self.assertEqual(50, SubscriptionTiers.TIER_1.get_max_voters())
        self.assertEqual(200, SubscriptionTiers.TIER_2.get_max_voters())

    def test_max_polls(self):
        self.assertEqual(10, SubscriptionTiers.FREE.get_max_polls())
        self.assertEqual(20, SubscriptionTiers.TIER_1.get_max_polls())
        self.assertEqual(40, SubscriptionTiers.TIER_2.get_max_polls())


class TestDatabaseCleanup(BotTestCase):
    def setUp(self):
        super().setUp()
        self.logger = logging.getLogger("test_cleanup")

    def test_prune_expired_contexts(self):
        user = self.user(90_000, "user")
        self.h.command(f"/{Command.START}", user=user)
        db_user = users.user_get_by_tele_id(user.id)
        PollCreationChatContext(
            user_id=db_user.get_user_id(),
            chat_id=user.id,
            poll_options=[],
            open_registration=True,
        ).save_state()
        contexts_api.message_context_save_state(
            db_user.get_user_id(), 1, MessageContextStateTypes.VOTE, "{}"
        )
        self._backdate_contexts(
            datetime.datetime.now()
            - constants.DELETE_CONTEXTS_BACKLOG
            - datetime.timedelta(hours=1)
        )

        misc.prune_expired_contexts()
        self.assertIsNone(
            contexts_api.callback_context_get_for_chat(
                db_user.get_user_id(), user.id
            )
        )
        self.assertIsNone(
            contexts_api.message_context_get_for_message(
                db_user.get_user_id(), 1
            )
        )

    @staticmethod
    def _backdate_contexts(stamp: datetime.datetime) -> None:
        """
        Move both context tables' timestamps into the past (fixture).
        """
        formatted = f"{stamp:%Y-%m-%d %H:%M:%S}"
        backend.execute_batch(
            "UPDATE callbackcontextstate SET last_updated_at = "
            f"'{formatted}';"
            "UPDATE messagecontextstate SET last_updated_at = "
            f"'{formatted}';"
        )

    def test_unreadable_context_row_is_dropped(self):
        """
        A stored context type this version does not know is dropped, and the
        user is told to start over rather than being stuck on the old row.
        """
        user = self.user(90_004, "user")
        self.h.command(f"/{Command.START}", user=user)
        db_user = users.user_get_by_tele_id(user.id)
        contexts_api.callback_context_save_state(
            db_user.get_user_id(), user.id,
            ChatContextStateTypes.POLL_CREATION, "{}"
        )
        backend.execute_batch(
            "UPDATE callbackcontextstate SET context_type = 'FROM_THE_FUTURE'"
        )

        response = self.h.send("some message", user=user)
        self.assert_text_contains(
            response, "Unexpected error loading chat context type"
        )
        self.assertIsNone(
            contexts_api.callback_context_get_for_chat(
                db_user.get_user_id(), user.id
            )
        )

    def test_prune_expired_payments(self):
        old = datetime.datetime.now() - (
            constants.RECEIPT_VALIDITY_BACKLOG * 3
        )
        unpaid = payments.payment_create(1, 1)
        paid = payments.payment_create(1, 1)
        payments.payment_update(paid.id, paid=True)
        formatted = f"{old:%Y-%m-%d %H:%M:%S}"
        backend.execute_batch(
            "UPDATE payments SET created_at = "
            f"'{formatted}' WHERE id IN ({unpaid.id}, {paid.id})"
        )

        misc.prune_expired_payments()
        self.assertIsNone(payments.payment_get(unpaid.id))
        self.assertIsNotNone(payments.payment_get(paid.id))

    def test_prune_deleted_users(self):
        user = self.user(90_001, "user")
        self.h.command(f"/{Command.START}", user=user)
        db_user = users.user_get_by_tele_id(user.id)
        users.user_soft_delete(
            db_user.id,
            datetime.datetime.now()
            - constants.DELETE_USERS_BACKLOG
            - datetime.timedelta(days=1),
        )

        users.user_prune_deleted_users(self.logger)
        self.assertIsNone(users.user_get_or_none_by_tele_id(user.id))

    def test_delete_account_removes_polls_and_handles_voters(self):
        creator = self.user(90_002, "creator")
        leaver = self.user(90_003, "leaver")
        self.h.command(f"/{Command.START}", user=leaver)
        leaver_db = users.user_get_by_tele_id(leaver.id)

        open_poll_id, _ = self.create_poll(
            creator=creator,
            voters=[f"#{leaver.id}"],
        )
        closed_poll_id, _ = self.create_poll(
            creator=creator,
            voters=[f"#{leaver.id}"],
        )
        self.close_poll(creator, closed_poll_id)
        own_poll_id, _ = self.create_poll(
            creator=leaver,
            voters=["@alice"],
        )

        # A chat context for the leaving user should also be removed.
        PollCreationChatContext(
            user_id=leaver_db.get_user_id(),
            chat_id=leaver.id,
            poll_options=[],
            open_registration=True,
        ).save_state()

        users.user_delete_account(leaver_db, self.logger)

        self.assertIsNone(
            users.user_get_or_none_by_tele_id(leaver.id)
        )
        self.assertIsNone(polls.poll_get_or_none(own_poll_id))
        self.assertIsNotNone(polls.poll_get_or_none(open_poll_id))
        self.assertEqual(
            1, polls.poll_get(open_poll_id).deleted_voters
        )
        self.assertFalse(
            voters.poll_voter_is_voter(open_poll_id, leaver_db.id)
        )

        # the closed poll keeps the registration, with the account unlinked
        closed_voters = voters.poll_voters_for_poll(closed_poll_id)
        self.assertEqual(1, len(closed_voters))
        self.assertIsNone(closed_voters[0].user_id)
        self.assertIsNone(
            contexts_api.callback_context_get_for_chat(
                leaver_db.id, leaver.id
            )
        )


if __name__ == "__main__":
    unittest.main()
