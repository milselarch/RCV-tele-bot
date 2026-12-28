"""
Callback + message conversation state.

The bot's conversation state (multi-step prompts: poll creation, `/vote`,
`/close_poll`, ...) lives in one row per (user, chat) or (user, message)
holding the JSON payload. It is carried as a string so the payload never
depends on a JSON column type.

Rows are typed per table: `CallbackContextRow` carries a
`ChatContextStateTypes`, `MessageContextRow` a `MessageContextStateTypes`, and
both parse the stored string when the row is built. A stored value this
version does not know cannot be represented, so the read raises
`UnknownContextType` (a `ValueError` carrying the row id) instead of handing
back a half-typed row.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, TypeAlias, TypeVar

from database import backend
from database.chat_context import (
    ChatContextStateTypes, MessageContextStateTypes
)

#: A context type as it appears in one of the two state tables.
ContextType: TypeAlias = ChatContextStateTypes | MessageContextStateTypes

#: The enum holding the types of one table (used to parse the stored string).
EnumT = TypeVar("EnumT", ChatContextStateTypes, MessageContextStateTypes)


class UnknownContextType(ValueError):
    """
    A stored `context_type` is not a value this version knows.

    The row cannot be typed, so the caller's only options are to drop it (a
    self-heal: the user starts the flow again) or to fail; `context_id` is
    carried so dropping it does not need a second lookup.
    """

    def __init__(self, context_id: int, raw_type: str):
        super().__init__(
            f"context #{context_id} has unknown context_type {raw_type!r}"
        )
        self.context_id = context_id
        self.raw_type = raw_type


@dataclass
class ContextStateRow(object):
    """
    The columns both conversation-state tables share.

    The concrete rows below add the table's key and the exact context type;
    this base is only what is common to both (and what the serializers need).
    """

    id: int
    user_id: int
    state: str
    last_updated_at: Any

    def deserialize_state(self) -> dict[str, Any]:
        return json.loads(self.state)

    def delete(self) -> bool:
        raise NotImplementedError

    def delete_instance(self) -> bool:
        """
        Alias of `delete()` (the old model's method name).
        """
        return self.delete()


@dataclass
class CallbackContextRow(ContextStateRow):
    """
    A `callbackcontextstate` row: the active flow of one chat.
    """

    context_type: ChatContextStateTypes
    chat_id: int

    def delete(self) -> bool:
        return callback_context_delete_row(self.id)


@dataclass
class MessageContextRow(ContextStateRow):
    """
    A `messagecontextstate` row: state attached to one bot message.
    """

    context_type: MessageContextStateTypes
    message_id: int

    def delete(self) -> bool:
        return message_context_delete_row(self.id)


def _parse_context_type(row, enum: type[EnumT]) -> EnumT:
    try:
        return enum(row.context_type)
    except ValueError as e:
        raise UnknownContextType(row.id, row.context_type) from e


def _callback_row(row) -> CallbackContextRow:
    return CallbackContextRow(
        id=row.id,
        user_id=row.user_id,
        chat_id=row.chat_id,
        context_type=_parse_context_type(row, ChatContextStateTypes),
        state=row.state,
        last_updated_at=row.last_updated_at,
    )


def _message_row(row) -> MessageContextRow:
    return MessageContextRow(
        id=row.id,
        user_id=row.user_id,
        message_id=row.message_id,
        context_type=_parse_context_type(row, MessageContextStateTypes),
        state=row.state,
        last_updated_at=row.last_updated_at,
    )


# ------------------------------------------------------ callback state --

def callback_context_get(
    user_id: int, chat_id: int, context_type: ContextType
) -> CallbackContextRow | None:
    """
    The stored state for this (user, chat, type); None when absent.
    """
    rust = backend.rust()
    try:
        return _callback_row(
            rust.callback_context_get(
                user_id=user_id,
                chat_id=chat_id,
                context_type=str(context_type),
            )
        )
    except backend.NotFound:
        return None


def callback_context_get_for_chat(
    user_id: int, chat_id: int
) -> CallbackContextRow | None:
    """
    The chat's current context row (any type); None when absent.
    """
    rust = backend.rust()
    try:
        return _callback_row(
            rust.callback_context_get_for_chat(
                user_id=user_id, chat_id=chat_id
            )
        )
    except backend.NotFound:
        return None


def callback_context_save_state(
    user_id: int, chat_id: int, context_type: ContextType, state_json: str
) -> CallbackContextRow:
    """
    Store the state, dropping the chat's other context types first.

    One chat can only be in one conversation flow at a time, so starting a new
    one replaces whatever was there.
    """
    return _callback_row(
        backend.rust().callback_context_save_state(
            user_id=user_id,
            chat_id=chat_id,
            context_type=str(context_type),
            state_json=state_json,
        )
    )


def callback_context_delete(
    user_id: int, chat_id: int, context_type: ContextType
) -> bool:
    """
    Drop this (user, chat, type) context; True if a row was removed.
    """
    return backend.rust().callback_context_delete(
        user_id=user_id, chat_id=chat_id, context_type=str(context_type)
    )


def callback_context_delete_row(context_id: int) -> bool:
    """
    Delete by primary key.
    """
    return backend.rust().callback_context_delete_by_id(context_id=context_id)


def prune_expired_callback_contexts() -> None:
    """
    Delete callback contexts older than the backlog window.
    """
    return backend.rust().prune_expired_callback_contexts()


# ------------------------------------------------------- message state --

def message_context_get(
    user_id: int, message_id: int, context_type: ContextType
) -> MessageContextRow | None:
    """
    The stored state for this (user, message, type); None when absent.
    """
    rust = backend.rust()
    try:
        return _message_row(
            rust.message_context_get(
                user_id=user_id,
                message_id=message_id,
                context_type=str(context_type),
            )
        )
    except backend.NotFound:
        return None


def message_context_get_for_message(
    user_id: int, message_id: int
) -> MessageContextRow | None:
    """
    The message's context row (any type); None when absent.
    """
    rust = backend.rust()
    try:
        return _message_row(
            rust.message_context_get_for_message(
                user_id=user_id, message_id=message_id
            )
        )
    except backend.NotFound:
        return None


def message_context_save_state(
    user_id: int, message_id: int, context_type: ContextType, state_json: str
) -> MessageContextRow:
    """
    Store the state for one (user, message, type).

    Unlike the callback variant this keeps the message's other context types:
    a vote prompt can coexist with other per-message state.
    """
    return _message_row(
        backend.rust().message_context_save_state(
            user_id=user_id,
            message_id=message_id,
            context_type=str(context_type),
            state_json=state_json,
        )
    )


def message_context_delete(
    user_id: int, message_id: int, context_type: ContextType
) -> bool:
    """
    Drop this (user, message, type) context; True if a row was removed.
    """
    return backend.rust().message_context_delete(
        user_id=user_id, message_id=message_id, context_type=str(context_type)
    )


def message_context_delete_row(context_id: int) -> bool:
    """
    Delete by primary key.
    """
    return backend.rust().message_context_delete_by_id(context_id=context_id)


def prune_expired_message_contexts() -> None:
    """
    Delete message contexts older than the backlog window.
    """
    return backend.rust().prune_expired_message_contexts()
