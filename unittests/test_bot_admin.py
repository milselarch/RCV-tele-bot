"""Tests for sudo/admin-only commands."""

from __future__ import annotations

import datetime
import unittest

from database import Payments, Polls, Users
from test_telegram_server.updates import FakeChat
from unittests.base import BotTestCase
from helpers.commands import Command


class TestInsertAndLookupUsers(BotTestCase):
    def test_insert_user_admin_creates_user(self):
        response = self.h.command(
            f"/{Command.INSERT_USER_ADMIN} 60000 alice", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "created")
        user = Users.get(Users.tele_id == 60000)
        self.assertEqual("alice", user.username)

    def test_insert_user_admin_with_at_prefix(self):
        response = self.h.command(
            f"/{Command.INSERT_USER_ADMIN} 60001 @bobby", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "created")
        user = Users.get(Users.tele_id == 60001)
        self.assertEqual("bobby", user.username)

    def test_insert_user_admin_existing_without_force(self):
        self.h.command(
            f"/{Command.INSERT_USER_ADMIN} 60002 alice", user=self.h.sudo_user
        )
        response = self.h.command(
            f"/{Command.INSERT_USER_ADMIN} 60002 alice", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "User already exists, use --force")

    def test_insert_user_admin_force_replaces_username(self):
        self.h.command(
            f"/{Command.INSERT_USER_ADMIN} 60003 alice", user=self.h.sudo_user
        )
        response = self.h.command(
            f"/{Command.INSERT_USER_ADMIN} 60003 new_alice --force",
            user=self.h.sudo_user,
        )
        self.assert_text_contains(response, "replaced")
        user = Users.get(Users.tele_id == 60003)
        self.assertEqual("new_alice", user.username)

    def test_insert_user_admin_no_arguments(self):
        response = self.h.command(
            f"/{Command.INSERT_USER_ADMIN}", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "Arguments not specified")

    def test_insert_user_admin_invalid_arguments(self):
        response = self.h.command(
            f"/{Command.INSERT_USER_ADMIN} not a user", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "Invalid arguments")

    def test_lookup_from_username_admin(self):
        Users.create(tele_id=60010, username="findme")
        Users.create(tele_id=60011, username="findme")
        response = self.h.command(
            f"/{Command.LOOKUP_FROM_USERNAME_ADMIN} findme",
            user=self.h.sudo_user,
        )
        self.assert_ok(response)
        self.assertIn("#60010", response.last_text)
        self.assertIn("#60011", response.last_text)

    def test_lookup_from_username_admin_no_username(self):
        response = self.h.command(
            f"/{Command.LOOKUP_FROM_USERNAME_ADMIN}", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "username not found")

    def test_lookup_from_username_admin_no_matches(self):
        response = self.h.command(
            f"/{Command.LOOKUP_FROM_USERNAME_ADMIN} nobody",
            user=self.h.sudo_user,
        )
        self.assert_ok(response)
        self.assertIn(
            "matching user_tele_ids for username [nobody]", response.last_text
        )


class TestVoteAdmin(BotTestCase):
    def _make_poll(self):
        creator = self.user(61_000, "creator")
        poll_id, _ = self.create_poll(
            creator=creator,
            voters=["@alice"],
            options=["A option", "B option"],
        )
        return creator, poll_id

    def test_vote_admin_with_username(self):
        creator, poll_id = self._make_poll()
        Users.create(tele_id=61001, username="alice")
        response = self.h.command(
            f"/{Command.VOTE_ADMIN} @alice {poll_id}: 1 > 2",
            user=self.h.sudo_user,
        )
        self.assert_text_contains(response, "vote has been registered")

    def test_vote_admin_with_tele_id(self):
        creator, poll_id = self._make_poll()
        Users.create(tele_id=61002, username="alice")
        response = self.h.command(
            f"/{Command.VOTE_ADMIN} #61002 {poll_id}: 2 > 1",
            user=self.h.sudo_user,
        )
        self.assert_text_contains(response, "vote has been registered")

    def test_vote_admin_with_username_and_id_creates_user(self):
        creator, poll_id = self._make_poll()
        response = self.h.command(
            f"/{Command.VOTE_ADMIN} @alice#61003 {poll_id}: 1",
            user=self.h.sudo_user,
        )
        self.assert_text_contains(response, "vote has been registered")
        self.assertTrue(Users.select().where(Users.tele_id == 61003).exists())

    def test_vote_admin_no_user(self):
        response = self.h.command(
            f"/{Command.VOTE_ADMIN}", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "no user specified")

    def test_vote_admin_no_poll_id(self):
        response = self.h.command(
            f"/{Command.VOTE_ADMIN} @alice", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "no poll_id specified (admin)")

    def test_vote_admin_bad_name_or_id(self):
        response = self.h.command(
            f"/{Command.VOTE_ADMIN} ?bad? 1: 1", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "bad name or id")

    def test_vote_admin_unknown_username(self):
        response = self.h.command(
            f"/{Command.VOTE_ADMIN} @nobody 1: 1", user=self.h.sudo_user
        )
        self.assert_text_contains(
            response, "No users with matching username found"
        )

    def test_vote_admin_ambiguous_username(self):
        Users.create(tele_id=61010, username="dupe")
        Users.create(tele_id=61011, username="dupe")
        response = self.h.command(
            f"/{Command.VOTE_ADMIN} @dupe 1: 1", user=self.h.sudo_user
        )
        self.assert_text_contains(
            response, "multiple users with same username"
        )

    def test_vote_admin_unknown_tele_id(self):
        response = self.h.command(
            f"/{Command.VOTE_ADMIN} #999999 1: 1", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "invalid user id: 999999")


class TestAdminPollStatus(BotTestCase):
    def test_close_poll_admin(self):
        creator = self.user(62_000, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        response = self.h.command(
            f"/{Command.CLOSE_POLL_ADMIN} {poll_id}", user=self.h.sudo_user
        )
        self.assert_ok(response)
        self.assertIn(f"poll {poll_id} has been unclosed", response.last_text)
        self.assertTrue(Polls.get_by_id(poll_id).closed)

    def test_unclose_poll_admin(self):
        creator = self.user(62_001, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        self.close_poll(creator, poll_id)
        response = self.h.command(
            f"/{Command.UNCLOSE_POLL_ADMIN} {poll_id}", user=self.h.sudo_user
        )
        self.assert_ok(response)
        self.assertIn(f"poll {poll_id} has been unclosed", response.last_text)
        self.assertFalse(Polls.get_by_id(poll_id).closed)

    def test_close_poll_admin_without_id(self):
        response = self.h.command(
            f"/{Command.CLOSE_POLL_ADMIN}", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "No poll id found")

    def test_close_poll_admin_invalid_id(self):
        response = self.h.command(
            f"/{Command.CLOSE_POLL_ADMIN} nope", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "invalid poll id")


class TestRefundAdmin(BotTestCase):
    def test_refund_success(self):
        receipt = Payments.create(
            user_id=1,
            amount=5,
            telegram_payment_charge_id="charge_123",
        )
        response = self.h.command(
            f"/{Command.REFUND_ADMIN} 60000 charge_123", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "Payment refunded successfully")
        self.assertIsNotNone(Payments.get_by_id(receipt.id).refunded_at)
        refund_call = response.last_call("refundStarPayment")
        self.assertIsNotNone(refund_call)
        self.assertEqual(60000, int(refund_call.params["user_id"]))
        self.assertEqual(
            "charge_123", refund_call.params["telegram_payment_charge_id"]
        )

    def test_refund_already_refunded(self):
        Payments.create(
            user_id=1,
            amount=5,
            telegram_payment_charge_id="charge_124",
            refunded_at=datetime.datetime.now(),
        )
        response = self.h.command(
            f"/{Command.REFUND_ADMIN} 60000 charge_124", user=self.h.sudo_user
        )
        self.assert_text_contains(
            response, "Payment has already been refunded"
        )

    def test_refund_unknown_payment(self):
        response = self.h.command(
            f"/{Command.REFUND_ADMIN} 60000 missing_charge",
            user=self.h.sudo_user,
        )
        self.assert_ok(response)
        self.assertIn("Payment db entry not found", response.texts[0])
        self.assertIn("Payment refunded successfully", response.last_text)

    def test_refund_invalid_format(self):
        response = self.h.command(
            f"/{Command.REFUND_ADMIN} only-one-arg", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "Format invalid")


class TestSendMessageAdmin(BotTestCase):
    def test_send_msg_admin(self):
        response = self.h.command(
            f"/{Command.SEND_MSG_ADMIN} -100123 hello there",
            user=self.h.sudo_user,
        )
        self.assert_text_contains(response, "Message sent")
        sent = response.last_call("sendMessage")
        # last sendMessage is the admin confirmation; locate the actual one.
        admin_send = next(
            call
            for call in response.calls_of("sendMessage")
            if call.text == "hello there"
        )
        self.assertEqual(-100123, admin_send.chat_id)

    def test_send_msg_admin_failure(self):
        self.h.server.fail_next("sendMessage", "Bad Request: chat not found")
        response = self.h.command(
            f"/{Command.SEND_MSG_ADMIN} 12345 payload", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "Failed to send message")


if __name__ == "__main__":
    unittest.main()
