"""Sanity tests for the fake Telegram Bot API server itself."""

from __future__ import annotations

import unittest

import requests

from test_telegram_server.constants import (
    TEST_BOT_TOKEN,
    TEST_BOT_USERNAME,
)
from test_telegram_server.server import FakeTelegramServer


class FakeTelegramServerTestCase(unittest.TestCase):
    def setUp(self):
        self.server = FakeTelegramServer().start()
        self.addCleanup(self.server.stop)

    def request(self, method: str, **params):
        return requests.post(
            f"{self.server.api_base_url}{TEST_BOT_TOKEN}/{method}",
            json=params,
            timeout=5,
        )

    def test_get_me_and_call_recording(self):
        response = self.request("getMe")
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(TEST_BOT_USERNAME, payload["result"]["username"])

        call = self.server.last_call("getMe")
        self.assertIsNotNone(call)
        self.assertEqual("getMe", call.method)

    def test_send_message_result_is_a_message(self):
        response = self.request(
            "sendMessage",
            chat_id=123,
            text="hello",
            _chat_type="private",
        )
        payload = response.json()
        self.assertTrue(payload["ok"])
        message = payload["result"]
        self.assertEqual("hello", message["text"])
        self.assertEqual(123, message["chat"]["id"])
        self.assertIn("message_id", message)

        call = self.server.last_call("sendMessage")
        self.assertEqual("hello", call.text)
        self.assertEqual(123, call.chat_id)

    def test_edit_message_text_keeps_message_id(self):
        response = self.request(
            "editMessageText",
            chat_id=123,
            message_id=77,
            text="updated",
        )
        payload = response.json()
        self.assertEqual(77, payload["result"]["message_id"])
        self.assertEqual("updated", payload["result"]["text"])

    def test_fail_next_returns_error_and_records_it(self):
        self.server.fail_next(
            "sendMessage", "Bad Request: nope", error_code=400
        )
        response = self.request("sendMessage", chat_id=1, text="x")
        self.assertEqual(400, response.status_code)
        payload = response.json()
        self.assertFalse(payload["ok"])
        self.assertIn("nope", payload["description"])

        call = self.server.last_call("sendMessage")
        self.assertIsNotNone(call)
        self.assertEqual("Bad Request: nope", call.error)

    def test_get_updates_returns_queued_updates_once(self):
        self.server.enqueue_update({"update_id": 1, "message": {"x": 1}})
        first = self.request("getUpdates").json()["result"]
        second = self.request("getUpdates").json()["result"]
        self.assertEqual([{"update_id": 1, "message": {"x": 1}}], first)
        self.assertEqual([], second)

    def test_wrong_token_is_rejected(self):
        response = requests.post(
            f"{self.server.url}/botwrong-token/getMe",
            json={},
            timeout=5,
        )
        self.assertEqual(401, response.status_code)
        self.assertFalse(response.json()["ok"])

    def test_set_response_override(self):
        self.server.set_response("getMe", {"id": 1, "is_bot": True})
        payload = self.request("getMe").json()
        self.assertEqual(1, payload["result"]["id"])
        self.server.clear_response_override("getMe")
        payload = self.request("getMe").json()
        self.assertEqual(TEST_BOT_USERNAME, payload["result"]["username"])


if __name__ == "__main__":
    unittest.main()
