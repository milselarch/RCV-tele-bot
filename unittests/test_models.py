"""Small model-level tests for DB cleanup and subscription limits."""

from __future__ import annotations

import datetime
import logging
import unittest

from database import (
    CallbackContextState,
    MessageContextState,
    Payments,
    PollVoters,
    Polls,
    Users,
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
        db_user = Users.get(Users.tele_id == user.id)
        PollCreationChatContext(
            user_id=db_user.get_user_id(),
            chat_id=user.id,
            poll_options=[],
            open_registration=True,
        ).save_state()
        MessageContextState.create(
            user=db_user.get_user_id(),
            message_id=1,
            context_type="VOTE",
            state="{}",
            last_updated_at=datetime.datetime.now()
            - constants.DELETE_CONTEXTS_BACKLOG
            - datetime.timedelta(hours=1),
        )
        CallbackContextState.update(
            last_updated_at=datetime.datetime.now()
            - constants.DELETE_CONTEXTS_BACKLOG
            - datetime.timedelta(hours=1)
        ).execute()

        CallbackContextState.prune_expired_contexts()
        MessageContextState.prune_expired_contexts()
        self.assertFalse(CallbackContextState.select().exists())
        self.assertFalse(MessageContextState.select().exists())

    def test_prune_expired_payments(self):
        old = datetime.datetime.now() - (
            constants.RECEIPT_VALIDITY_BACKLOG * 3
        )
        unpaid = Payments.create(user_id=1, amount=1)
        paid = Payments.create(user_id=1, amount=1, paid=True)
        Payments.update(created_at=old).where(
            Payments.id.in_([unpaid.id, paid.id])
        ).execute()

        Payments.prune_expired()
        self.assertFalse(
            Payments.select().where(Payments.id == unpaid.id).exists()
        )
        self.assertTrue(
            Payments.select().where(Payments.id == paid.id).exists()
        )

    def test_prune_deleted_users(self):
        user = self.user(90_001, "user")
        self.h.command(f"/{Command.START}", user=user)
        db_user = Users.get(Users.tele_id == user.id)
        Users.update(
            deleted_at=datetime.datetime.now()
            - constants.DELETE_USERS_BACKLOG
            - datetime.timedelta(days=1)
        ).where(Users.id == db_user.id).execute()

        Users.prune_deleted_users(self.logger)
        self.assertFalse(Users.select().where(Users.id == db_user.id).exists())

    def test_delete_account_removes_polls_and_handles_voters(self):
        creator = self.user(90_002, "creator")
        leaver = self.user(90_003, "leaver")
        self.h.command(f"/{Command.START}", user=leaver)
        leaver_db = Users.get(Users.tele_id == leaver.id)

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

        leaver_db.delete_account(self.logger)

        self.assertFalse(
            Users.select().where(Users.id == leaver_db.id).exists()
        )
        self.assertFalse(
            Polls.select().where(Polls.id == own_poll_id).exists()
        )
        self.assertTrue(
            Polls.select().where(Polls.id == open_poll_id).exists()
        )
        self.assertEqual(1, Polls.get_by_id(open_poll_id).deleted_voters)
        self.assertFalse(
            PollVoters.select()
            .where(
                (PollVoters.poll == open_poll_id)
                & (PollVoters.user == leaver_db.id)
            )
            .exists()
        )

        closed_voter = PollVoters.get(
            (PollVoters.poll == closed_poll_id)
            & (PollVoters.user.is_null(True))
        )
        self.assertIsNone(closed_voter.user)
        self.assertFalse(
            CallbackContextState.select()
            .where(CallbackContextState.user == leaver_db.id)
            .exists()
        )


if __name__ == "__main__":
    unittest.main()
