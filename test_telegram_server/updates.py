"""Helpers that build Telegram ``Update`` objects for the tests.

The bot normally receives updates from Telegram's ``getUpdates`` endpoint.
Because the fake Bot API server records *outgoing* calls, tests feed incoming
updates straight into ``Application.process_update`` using the factories here.
The updates are still ordinary PTB ``Update`` instances, so the whole handler
stack (command parsing, filters, middleware, contexts) is exercised exactly as
it is in production.
"""

from __future__ import annotations

import itertools
import json
import time

from dataclasses import dataclass
from typing import Any, Optional

from telegram import Update

from test_telegram_server.constants import bot_user_dict


@dataclass(frozen=True)
class FakeUser(object):
    id: int
    username: Optional[str] = None
    first_name: str = "Test User"
    last_name: Optional[str] = None
    is_bot: bool = False

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "is_bot": self.is_bot,
            "first_name": self.first_name,
        }
        if self.username is not None:
            payload["username"] = self.username
        if self.last_name is not None:
            payload["last_name"] = self.last_name
        return payload

    @property
    def mention(self) -> str:
        return f"@{self.username}" if self.username else f"#{self.id}"


@dataclass(frozen=True)
class FakeChat(object):
    id: int
    type: str = "private"
    title: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"id": self.id, "type": self.type}
        if self.title is not None:
            payload["title"] = self.title
        return payload

    @classmethod
    def private(cls, user: FakeUser) -> FakeChat:
        return cls(id=user.id, type="private")

    @classmethod
    def group(
        cls,
        chat_id: int = -1_000_000_001,
        title: str = "Test Group",
    ) -> FakeChat:
        return cls(id=chat_id, type="group", title=title)


def _chat_dict(chat: FakeChat | int) -> dict[str, Any]:
    if isinstance(chat, FakeChat):
        return chat.to_dict()
    chat_type = "private" if chat >= 0 else "group"
    payload: dict[str, Any] = {"id": chat, "type": chat_type}
    if chat_type == "group":
        payload["title"] = "Test Group"
    return payload


class UpdateFactory(object):
    """Builds PTB ``Update`` objects for a specific bot instance."""

    def __init__(self, bot):
        self.bot = bot
        self._update_ids = itertools.count(1)
        self._message_ids = itertools.count(1)
        self._callback_ids = itertools.count(1)
        self._pre_checkout_ids = itertools.count(1)

    # ------------------------------------------------------------------ #
    # generic update helpers
    # ------------------------------------------------------------------ #
    def _wrap(self, field: str, payload: dict[str, Any]) -> Update:
        raw_update = {
            "update_id": next(self._update_ids),
            field: payload,
        }
        update = Update.de_json(raw_update, self.bot)
        assert update is not None
        return update

    def message_payload(
        self,
        user: FakeUser,
        chat: FakeChat | int,
        text: str,
        message_id: Optional[int] = None,
        from_user: Optional[FakeUser] = None,
        **extra: Any,
    ) -> dict[str, Any]:
        if message_id is None:
            message_id = next(self._message_ids)

        payload: dict[str, Any] = {
            "message_id": message_id,
            "date": int(time.time()),
            "chat": _chat_dict(chat),
            "from": (from_user or user).to_dict(),
            "text": text,
        }
        stripped = text.lstrip()
        if stripped.startswith("/"):
            first_whitespace = text.find(" ")
            newline_index = text.find("\n")
            end_candidates = [
                index
                for index in (first_whitespace, newline_index)
                if index != -1
            ]
            command_end = min(end_candidates) if end_candidates else len(text)
            payload["entities"] = [
                {
                    "type": "bot_command",
                    "offset": len(text) - len(stripped),
                    "length": command_end,
                }
            ]
        payload.update(extra)
        return payload

    def message(
        self,
        user: FakeUser,
        chat: FakeChat | int,
        text: str,
        message_id: Optional[int] = None,
        from_user: Optional[FakeUser] = None,
        **extra: Any,
    ) -> Update:
        return self._wrap(
            "message",
            self.message_payload(
                user=user,
                chat=chat,
                text=text,
                message_id=message_id,
                from_user=from_user,
                **extra,
            ),
        )

    def callback_query(
        self,
        user: FakeUser,
        chat: FakeChat | int,
        data: str,
        message_id: Optional[int] = None,
        message_text: str = "",
    ) -> Update:
        if message_id is None:
            message_id = next(self._message_ids)

        message = {
            "message_id": message_id,
            "date": int(time.time()),
            "chat": _chat_dict(chat),
            "from": bot_user_dict(),
            "text": message_text,
        }
        payload = {
            "id": str(next(self._callback_ids)),
            "from": user.to_dict(),
            "chat_instance": "test-chat-instance",
            "data": data,
            "message": message,
        }
        return self._wrap("callback_query", payload)

    def pre_checkout_query(
        self,
        user: FakeUser,
        invoice_payload: str,
        currency: str = "XTR",
        total_amount: int = 1,
    ) -> Update:
        payload = {
            "id": str(next(self._pre_checkout_ids)),
            "from": user.to_dict(),
            "currency": currency,
            "total_amount": total_amount,
            "invoice_payload": invoice_payload,
        }
        return self._wrap("pre_checkout_query", payload)

    def successful_payment_message(
        self,
        user: FakeUser,
        chat: FakeChat | int,
        invoice_payload: str,
        telegram_payment_charge_id: str,
        provider_payment_charge_id: str = "provider-charge-id",
        currency: str = "XTR",
        total_amount: int = 1,
    ) -> Update:
        successful_payment = {
            "currency": currency,
            "total_amount": total_amount,
            "invoice_payload": invoice_payload,
            "telegram_payment_charge_id": telegram_payment_charge_id,
            "provider_payment_charge_id": provider_payment_charge_id,
        }
        return self.message(
            user=user,
            chat=chat,
            text="Payment successful",
            successful_payment=successful_payment,
        )

    def web_app_data_message(
        self,
        user: FakeUser,
        chat: FakeChat | int,
        data: dict[str, Any] | str,
        button_text: str = "Vote",
    ) -> Update:
        raw_data = data if isinstance(data, str) else json.dumps(data)
        return self.message(
            user=user,
            chat=chat,
            text="web app data",
            web_app_data={"data": raw_data, "button_text": button_text},
        )


def callback_data(command: str, **kwargs: Any) -> str:
    """Serialise callback data the same way ``PollService`` does."""
    return json.dumps({"command": str(command), **kwargs})
