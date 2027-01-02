"""Tests for the payment / max-voter-limit flows."""

from __future__ import annotations

import datetime
import json
import unittest

from database import backend
from database.api import payments, polls, users
from helpers import constants, strings
from handlers.payment_handlers import IncreaseVoterLimitParams
from unittests.base import BotTestCase
from helpers.commands import Command


class PaymentTestCase(BotTestCase):
    def make_poll(self):
        creator = self.user(70_000, "creator")
        poll_id, _ = self.create_poll(creator=creator, voters=["@alice"])
        return creator, poll_id

    def send_max_voters_invoice(self, creator, poll_id, new_max_voters=24):
        response = self.h.command(
            f"/{Command.SET_MAX_VOTERS} {poll_id} {new_max_voters}",
            user=creator,
        )
        self.assert_ok(response)
        invoice_call = response.last_call("sendInvoice")
        self.assertIsNotNone(invoice_call)
        creator_id = users.user_get_by_tele_id(creator.id).id
        receipt = payments.payment_list_by_user(creator_id)[-1]
        return response, invoice_call, receipt

    def payment_amount(self, voters_increase: int) -> int:
        return -(-voters_increase // 4)


class TestSetMaxVoters(PaymentTestCase):
    def test_set_max_voters_no_args_starts_context(self):
        response = self.h.command(f"/{Command.SET_MAX_VOTERS}")
        self.assert_text_contains(response, strings.ENTER_POLL_ID_PROMPT)

    def test_set_max_voters_poll_id_only_prompts_for_limit(self):
        creator, poll_id = self.make_poll()
        response = self.h.command(
            f"/{Command.SET_MAX_VOTERS} {poll_id}", user=creator
        )
        self.assert_ok(response)
        self.assertIn(
            f"Enter the new maximum number of voters that can vote for "
            f"poll #{poll_id}",
            response.last_text,
        )
        self.assertIn("current limit is 20", response.last_text)

    def test_set_max_voters_sends_invoice(self):
        creator, poll_id = self.make_poll()
        response, invoice_call, receipt = self.send_max_voters_invoice(
            creator, poll_id, 24
        )
        self.assertEqual(
            f"Increase voter limit for Poll #{poll_id}",
            invoice_call.params["title"],
        )
        self.assertEqual("XTR", invoice_call.params["currency"])
        self.assertEqual(1, invoice_call.params["prices"][0]["amount"])
        self.assertEqual(
            f"receipt={receipt.id}", invoice_call.params["start_parameter"]
        )
        self.assertEqual(1, receipt.amount)
        self.assertFalse(receipt.paid)
        # sanity-check that the payload round-trips
        invoice = IncreaseVoterLimitParams.safe_load_from_json(
            receipt.invoice_payload
        ).unwrap()
        self.assertEqual(poll_id, invoice.poll_id)

    def test_set_max_voters_invalid_arguments(self):
        response = self.h.command(f"/{Command.SET_MAX_VOTERS} not numbers")
        self.assert_text_contains(response, "Invalid arguments")

    def test_set_max_voters_not_creator(self):
        creator, poll_id = self.make_poll()
        stranger = self.user(70_001, "stranger")
        response = self.h.command(
            f"/{Command.SET_MAX_VOTERS} {poll_id}", user=stranger
        )
        self.assert_text_contains(response, strings.MAX_VOTERS_NOT_EDITABLE)

    def test_set_max_voters_lower_than_current(self):
        creator, poll_id = self.make_poll()
        response = self.h.command(
            f"/{Command.SET_MAX_VOTERS} {poll_id} 10", user=creator
        )
        self.assert_text_contains(response, strings.INVALID_MAX_VOTERS)

    def test_set_max_voters_interactive_context(self):
        creator, poll_id = self.make_poll()
        self.h.command(f"/{Command.SET_MAX_VOTERS}", user=creator)
        response = self.h.send(str(poll_id), user=creator)
        self.assertIn("current limit is 20", response.last_text)
        response = self.h.send("24", user=creator)
        self.assert_ok(response)
        self.assertIsNotNone(response.last_call("sendInvoice"))

    def test_set_max_voters_context_invalid_poll_id(self):
        creator = self.user(70_002, "creator")
        self.h.command(f"/{Command.SET_MAX_VOTERS}", user=creator)
        response = self.h.send("not-an-id", user=creator)
        self.assert_text_contains(response, "Invalid poll ID")

    def test_set_max_voters_context_non_integer_limit(self):
        creator, poll_id = self.make_poll()
        self.h.command(f"/{Command.SET_MAX_VOTERS}", user=creator)
        self.h.send(str(poll_id), user=creator)
        response = self.h.send("not-a-number", user=creator)
        self.assert_text_contains(
            response, "New maximum number of voters must be an integer"
        )

    def test_done_in_set_max_voters_context_without_poll_id(self):
        creator = self.user(70_010, "creator")
        self.h.command(f"/{Command.SET_MAX_VOTERS}", user=creator)
        response = self.h.command(f"/{Command.DONE}", user=creator)
        self.assert_text_contains(response, strings.ENTER_POLL_ID_PROMPT)

    def test_done_in_set_max_voters_context_with_poll_id(self):
        creator, poll_id = self.make_poll()
        self.h.command(f"/{Command.SET_MAX_VOTERS} {poll_id}", user=creator)
        response = self.h.command(f"/{Command.DONE}", user=creator)
        self.assert_ok(response)
        self.assertIn("current limit is 20", response.last_text)


class TestPreCheckout(PaymentTestCase):
    def test_pre_checkout_valid_invoice(self):
        creator, poll_id = self.make_poll()
        _, _, receipt = self.send_max_voters_invoice(creator, poll_id)
        response = self.h.pre_checkout(receipt.invoice_payload, user=creator)
        self.assert_ok(response)
        answer = response.last_call("answerPreCheckoutQuery")
        self.assertIsNotNone(answer)
        self.assertTrue(answer.params["ok"])

    def test_pre_checkout_invalid_payload(self):
        creator, poll_id = self.make_poll()
        response = self.h.pre_checkout("not-json", user=creator)
        answer = response.last_call("answerPreCheckoutQuery")
        self.assertFalse(answer.params["ok"])
        self.assertIn(
            "Error loading invoice info", answer.params["error_message"]
        )

    def test_pre_checkout_unknown_receipt(self):
        payload = json.dumps(
            {
                "invoice_type": "INCREASE_VOTER_LIMIT",
                "payment_id": 999999,
                "poll_id": 1,
                "voters_increase": 4,
            }
        )
        response = self.h.pre_checkout(payload, user=self.user(71_000, "user"))
        answer = response.last_call("answerPreCheckoutQuery")
        self.assertFalse(answer.params["ok"])
        self.assertIn(
            "Payment form has expired (1)", answer.params["error_message"]
        )

    def test_pre_checkout_expired_receipt(self):
        creator, poll_id = self.make_poll()
        _, _, receipt = self.send_max_voters_invoice(creator, poll_id)
        expired = (
            backend.now()
            - constants.RECEIPT_VALIDITY_BACKLOG
            - datetime.timedelta(hours=1)
        )
        backend.execute_batch(
            "UPDATE payments SET created_at = "
            f"'{expired:%Y-%m-%d %H:%M:%S}' WHERE id = {receipt.id}"
        )
        response = self.h.pre_checkout(receipt.invoice_payload, user=creator)
        answer = response.last_call("answerPreCheckoutQuery")
        self.assertFalse(answer.params["ok"])
        self.assertIn(
            "Payment form has expired (2)", answer.params["error_message"]
        )

    def test_pre_checkout_closed_poll(self):
        creator, poll_id = self.make_poll()
        _, _, receipt = self.send_max_voters_invoice(creator, poll_id)
        self.close_poll(creator, poll_id)
        response = self.h.pre_checkout(receipt.invoice_payload, user=creator)
        answer = response.last_call("answerPreCheckoutQuery")
        self.assertFalse(answer.params["ok"])
        self.assertIn(
            f"Poll #{poll_id} has been closed already",
            answer.params["error_message"],
        )

    def test_pre_checkout_maintenance_mode(self):
        creator, poll_id = self.make_poll()
        _, _, receipt = self.send_max_voters_invoice(creator, poll_id)
        self.h.command(
            f"/{Command.ENTER_MAINTENANCE_ADMIN}", user=self.h.sudo_user
        )
        response = self.h.pre_checkout(receipt.invoice_payload, user=creator)
        answer = response.last_call("answerPreCheckoutQuery")
        self.assertFalse(answer.params["ok"])
        self.assertIn("maintenance mode", answer.params["error_message"])

        self.h.command(
            f"/{Command.EXIT_MAINTENANCE_ADMIN}", user=self.h.sudo_user
        )
        response = self.h.pre_checkout(receipt.invoice_payload, user=creator)
        answer = response.last_call("answerPreCheckoutQuery")
        self.assertTrue(answer.params["ok"])


class TestSuccessfulPayment(PaymentTestCase):
    def test_successful_payment_updates_poll_limit(self):
        creator, poll_id = self.make_poll()
        _, _, receipt = self.send_max_voters_invoice(creator, poll_id, 24)
        response = self.h.successful_payment(
            receipt.invoice_payload,
            "telegram_charge_1",
            user=creator,
        )
        self.assert_ok(response)
        self.assertIn("Payment successful", response.texts[0])
        self.assertIn(
            f"The maximum number of voters for poll #{poll_id}",
            response.last_text,
        )
        self.assertIn("from 20 to 24", response.last_text)

        poll = polls.poll_get(poll_id)
        self.assertEqual(24, poll.max_voters)
        receipt = payments.payment_get(receipt.id)
        self.assertTrue(receipt.paid)
        self.assertTrue(receipt.processed)
        self.assertEqual(
            "telegram_charge_1", receipt.telegram_payment_charge_id
        )

    def test_successful_payment_invalid_payload(self):
        response = self.h.successful_payment(
            "not-json", "telegram_charge_2",
            user=self.user(72_000, "user"),
        )
        self.assertFalse(response.errors)
        self.assert_text_contains(response, "Error loading invoice info")

    def test_nested_handler_invalid_payload(self):
        # valid invoice_type, but missing poll_id / voters_increase
        payload = json.dumps({"invoice_type": "INCREASE_VOTER_LIMIT"})
        response = self.h.successful_payment(
            payload, "telegram_charge_4",
            user=self.user(72_002, "user"),
        )
        self.assertFalse(response.errors)
        self.assert_text_contains(response, "Error loading invoice info")

    def test_nested_handler_missing_poll(self):
        receipt = payments.payment_create(1, 1)
        payload = json.dumps({
            "invoice_type": "INCREASE_VOTER_LIMIT",
            "payment_id": receipt.id,
            "poll_id": 999999,
            "voters_increase": 4,
        })
        response = self.h.successful_payment(
            payload, "telegram_charge_5",
            user=self.user(72_003, "user"),
        )
        self.assertFalse(response.errors)
        self.assert_text_contains(response, "Failed to get poll #999999")
        self.assertFalse(payments.payment_get(receipt.id).processed)

    def test_nested_handler_missing_receipt(self):
        payload = json.dumps(
            {
                "invoice_type": "INCREASE_VOTER_LIMIT",
                "payment_id": 999999,
                "poll_id": 1,
                "voters_increase": 4,
            }
        )
        response = self.h.successful_payment(
            payload,
            "telegram_charge_3",
            user=self.user(72_001, "user"),
        )
        self.assert_ok(response)
        self.assertIn("Error loading receipt", response.last_text)


class TestPaymentStartParam(PaymentTestCase):
    def test_start_receipt_sends_invoice_again(self):
        creator, poll_id = self.make_poll()
        _, _, receipt = self.send_max_voters_invoice(creator, poll_id, 24)
        response = self.h.command(
            f"/{Command.START} receipt={receipt.id}", user=creator
        )
        self.assert_ok(response)
        invoice_call = response.last_call("sendInvoice")
        self.assertIsNotNone(invoice_call)
        self.assertEqual(
            f"Increase voter limit for Poll #{poll_id}",
            invoice_call.params["title"],
        )

    def test_start_receipt_unknown_payment(self):
        creator = self.user(73_000, "creator")
        response = self.h.command(
            f"/{Command.START} receipt=999999", user=creator
        )
        self.assert_text_contains(response, "Payment form has expired (3)")

    def test_start_receipt_invalid_payment_id(self):
        creator = self.user(73_001, "creator")
        response = self.h.command(
            f"/{Command.START} receipt=not-an-id", user=creator
        )
        self.assert_text_contains(response, "Invalid payment id")

    def test_start_receipt_invalid_invoice_payload(self):
        creator = self.user(73_002, "creator")
        receipt = payments.payment_create(1, 1, invoice_payload="not-json")
        response = self.h.command(
            f"/{Command.START} receipt={receipt.id}", user=creator
        )
        self.assert_text_contains(response, "Failed to load invoice (1)")

    def test_start_receipt_poll_not_owned(self):
        creator, poll_id = self.make_poll()
        _, _, receipt = self.send_max_voters_invoice(creator, poll_id)
        stranger = self.user(73_003, "stranger")
        response = self.h.command(
            f"/{Command.START} receipt={receipt.id}", user=stranger
        )
        self.assert_text_contains(response, strings.MAX_VOTERS_NOT_EDITABLE)


class TestMaintenanceAdmin(PaymentTestCase):
    def test_enter_and_exit_maintenance(self):
        response = self.h.command(
            f"/{Command.ENTER_MAINTENANCE_ADMIN}", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "Maintenance mode entered")
        self.assertTrue(self.h.bot.payment_handlers.maintenance)

        response = self.h.command(
            f"/{Command.EXIT_MAINTENANCE_ADMIN}", user=self.h.sudo_user
        )
        self.assert_text_contains(response, "Maintenance mode exited")
        self.assertFalse(self.h.bot.payment_handlers.maintenance)

    def test_maintenance_commands_are_admin_only(self):
        response = self.h.command(
            f"/{Command.ENTER_MAINTENANCE_ADMIN}",
            user=self.user(74_000, "normal"),
        )
        self.assert_text_contains(response, "ACCESS DENIED")


class TestPaySupport(PaymentTestCase):
    def test_paysupport_prompts_for_details(self):
        user = self.user(75_000, "user")
        response = self.h.command(f"/{Command.PAY_SUPPORT}", user=user)
        self.assert_ok(response)
        self.assertIn("payment reference ID", response.last_text)
        self.assertIn("reason for creating", response.last_text)

    def test_paysupport_creates_ticket_and_notifies_sudo(self):
        user = self.user(75_001, "user")
        self.h.command(f"/{Command.PAY_SUPPORT}", user=user)
        response = self.h.send("ref123 reason text", user=user)
        self.assert_ok(response)
        self.assertIn("Support ticket #", response.last_text)
        tickets = payments.support_ticket_list()
        self.assertEqual(1, len(tickets))
        ticket = tickets[-1]
        self.assertEqual("ref123 reason text", ticket.info)
        self.assertTrue(ticket.is_payment_support)

        sudo_message = next(
            call
            for call in response.calls_of("sendMessage")
            if call.chat_id == self.h.sudo_id
        )
        self.assertIn("SUPPORT TICKET FROM USER", sudo_message.text)
        self.assertIn("ref123 reason text", sudo_message.text)

    def test_paysupport_single_word_message_creates_ticket(self):
        user = self.user(75_002, "user")
        self.h.command(f"/{Command.PAY_SUPPORT}", user=user)
        response = self.h.send("details", user=user)
        self.assert_text_contains(response, "Support ticket #")
        self.assertEqual(
            "details", payments.support_ticket_list()[-1].info
        )

    def test_paysupport_start_without_details_prompts(self):
        user = self.user(75_003, "user")
        self.h.command(f"/{Command.PAY_SUPPORT}", user=user)
        response = self.h.command("/start", user=user)
        self.assert_text_contains(
            response, "Please provide your support ticket details"
        )
        self.assertEqual([], payments.support_ticket_list())


if __name__ == "__main__":
    unittest.main()
