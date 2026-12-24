"""Callback + message conversation state.

The bot's conversation state (`polloptions`-like multi-step prompts: poll
creation, `/vote`, `/close_poll`, ...) lives in one row per (user, chat) or
(user, message) holding the JSON payload. It is carried as a string so the
payload never depends on a JSON column type.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from database import backend


@dataclass
class ContextStateRow:
    """A row of either conversation-state table.

    `context_type` stays the raw stored string; `get_context_type()` maps it to
    the enum (or returns the `ValueError` when the row holds an unknown type).
    `chat_id` vs `message_id` decides which table the row belongs to.
    """

    id: int
    user_id: int
    context_type: str
    state: str
    last_updated_at: Any
    chat_id: int | None = None
    message_id: int | None = None

    def get_context_type(self):
        from result import Err, Ok
        from database.chat_context import (
            ChatContextStateTypes, MessageContextStateTypes
        )

        enum = (
            ChatContextStateTypes
            if self.chat_id is not None
            else MessageContextStateTypes
        )
        try:
            return Ok(enum(self.context_type))
        except ValueError as e:
            return Err(e)

    def deserialize_state(self) -> dict[str, Any]:
        return json.loads(self.state)

    def delete(self) -> bool:
        """Delete this row (the pre-port ``row.delete_instance()``)."""
        from database import api

        if self.chat_id is not None:
            return api.contexts.callback_context_delete_row(self.id)
        return api.contexts.message_context_delete_row(self.id)

    def delete_instance(self) -> bool:
        """Alias of `delete()` (the old model's method name)."""
        return self.delete()


def _callback_row(row) -> ContextStateRow:
    return ContextStateRow(
        id=row.id,
        user_id=row.user_id,
        chat_id=row.chat_id,
        context_type=row.context_type,
        state=row.state,
        last_updated_at=row.last_updated_at,
    )


def _message_row(row) -> ContextStateRow:
    return ContextStateRow(
        id=row.id,
        user_id=row.user_id,
        message_id=row.message_id,
        context_type=row.context_type,
        state=row.state,
        last_updated_at=row.last_updated_at,
    )


# ------------------------------------------------------------ callback state --

def callback_context_get(user_id: int, chat_id: int, context_type):
    """The stored state for this (user, chat, type); None when absent."""
    rust = backend.rust()
    try:
        return _callback_row(
            rust.callback_context_get(user_id, chat_id, str(context_type))
        )
    except rust.NotFound:
        return None


def callback_context_get_for_chat(user_id: int, chat_id: int):
    """The chat's current context row (any type); None when absent."""
    rust = backend.rust()
    try:
        return _callback_row(
            rust.callback_context_get_for_chat(user_id, chat_id)
        )
    except rust.NotFound:
        return None


def callback_context_save_state(user_id: int, chat_id: int, context_type, state_json: str):
    """Store the state, dropping the chat's other context types first.

    One chat can only be in one conversation flow at a time, so starting a new
    one replaces whatever was there.
    """
    return _callback_row(
        backend.rust().callback_context_save_state(
            user_id, chat_id, str(context_type), state_json
        )
    )


def callback_context_delete(user_id: int, chat_id: int, context_type) -> bool:
    """Drop this (user, chat, type) context; True if a row was removed."""
    return backend.rust().callback_context_delete(
        user_id, chat_id, str(context_type)
    )


def callback_context_delete_row(context_id: int) -> bool:
    """Delete by primary key."""
    return backend.rust().callback_context_delete_by_id(context_id)


def prune_expired_callback_contexts() -> None:
    """Delete callback contexts older than the backlog window."""
    return backend.rust().prune_expired_callback_contexts()


# ------------------------------------------------------------- message state --

def message_context_get(user_id: int, message_id: int, context_type):
    """The stored state for this (user, message, type); None when absent."""
    rust = backend.rust()
    try:
        return _message_row(
            rust.message_context_get(user_id, message_id, str(context_type))
        )
    except rust.NotFound:
        return None


def message_context_get_for_message(user_id: int, message_id: int):
    """The message's context row (any type); None when absent."""
    rust = backend.rust()
    try:
        return _message_row(
            rust.message_context_get_for_message(user_id, message_id)
        )
    except rust.NotFound:
        return None


def message_context_save_state(user_id: int, message_id: int, context_type, state_json: str):
    """Store the state for one (user, message, type).

    Unlike the callback variant this keeps the message's other context types:
    a vote prompt can coexist with other per-message state.
    """
    return _message_row(
        backend.rust().message_context_save_state(
            user_id, message_id, str(context_type), state_json
        )
    )


def message_context_delete(
    user_id: int, message_id: int, context_type
) -> bool:
    """Drop this (user, message, type) context; True if a row was removed."""
    return backend.rust().message_context_delete(
        user_id, message_id, str(context_type)
    )


def message_context_delete_row(context_id: int) -> bool:
    """Delete by primary key."""
    return backend.rust().message_context_delete_by_id(context_id)


def prune_expired_message_contexts() -> None:
    """Delete message contexts older than the backlog window."""
    return backend.rust().prune_expired_message_contexts()
