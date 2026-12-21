"""Callback + message conversation state.

Ports of `database/callback_context_state.py` and
`database/message_context_state.py` — the state is carried as a JSON
string so both backends see exactly the same payload.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from database import backend, db
from helpers.constants import DELETE_CONTEXTS_BACKLOG
from database.database import CallbackContextState, MessageContextState


def _now():
    return backend.now()


@dataclass
class ContextStateRow:
    """Backend-neutral view of a context-state row.

    `context_type` stays the raw string that is stored in the DB; use
    `get_context_type()` to get the enum (or the error that the string is
    not a known type, which is what the python model exposes).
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
        from database.callback_context_state import ChatContextStateTypes
        from database.message_context_state import MessageContextStateTypes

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
        """Alias kept for call sites ported from the peewee models."""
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
    """`CallbackContextState.build_from_fields(user, chat, type).safe_get()`."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return _callback_row(
                rust.callback_context_get(user_id, chat_id, str(context_type))
            )
        except rust.NotFound:
            return None
    res = CallbackContextState.build_from_fields(
        user_id=user_id, chat_id=chat_id, context_type=context_type
    ).safe_get()
    return None if res.is_err() else _callback_row(res.unwrap())


def callback_context_get_for_chat(user_id: int, chat_id: int):
    """`CallbackContextState.build_from_fields(user, chat).safe_get()`."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return _callback_row(
                rust.callback_context_get_for_chat(user_id, chat_id)
            )
        except rust.NotFound:
            return None
    res = CallbackContextState.build_from_fields(
        user_id=user_id, chat_id=chat_id
    ).safe_get()
    return None if res.is_err() else _callback_row(res.unwrap())


def callback_context_save_state(user_id: int, chat_id: int, context_type, state_json: str):
    """`SerializableChatContext.save_state()`.

    Drops rows for *other* context types in the same chat, then
    get_or_creates the (user, chat, type) row and refreshes its state.
    """
    if backend.is_rust():
        return _callback_row(
            backend.rust().callback_context_save_state(
                user_id, chat_id, str(context_type), state_json
            )
        )
    with db.atomic():
        CallbackContextState.delete().where(
            (CallbackContextState.user == user_id) &
            (CallbackContextState.chat_id == chat_id) &
            (CallbackContextState.context_type != str(context_type))
        ).execute()
        # `state` is NOT NULL with no DB default, so it has to be part of the
        # creating INSERT (peewee's plain get_or_create omits it).
        row, _ = CallbackContextState.get_or_create(
            user=user_id,
            chat_id=chat_id,
            context_type=str(context_type),
            defaults={"state": state_json, "last_updated_at": _now()},
        )
        row.state = state_json
        row.last_updated_at = _now()
        row.save()
        return _callback_row(row)


def callback_context_delete(user_id: int, chat_id: int, context_type) -> bool:
    """`SerializableChatContext.delete_context(user_id, chat_id)`."""
    if backend.is_rust():
        return backend.rust().callback_context_delete(
            user_id, chat_id, str(context_type)
        )
    with db.atomic():
        res = CallbackContextState.build_from_fields(
            user_id=user_id, chat_id=chat_id, context_type=context_type
        ).safe_get()
        if res.is_err():
            return False
        res.unwrap().delete_instance()
        return True


def callback_context_delete_row(context_id: int) -> bool:
    """`context_state.delete()` — delete by primary key."""
    if backend.is_rust():
        return backend.rust().callback_context_delete_by_id(context_id)
    return CallbackContextState.delete().where(
        CallbackContextState.id == context_id
    ).execute() > 0


def prune_expired_callback_contexts() -> None:
    # NB: the DELETE is inlined rather than delegating to the model's
    # `prune_expired_contexts`, which itself calls this function.
    if backend.is_rust():
        return backend.rust().prune_expired_callback_contexts()
    cutoff = _now() - DELETE_CONTEXTS_BACKLOG
    CallbackContextState.delete().where(
        CallbackContextState.last_updated_at < cutoff
    ).execute()


# ------------------------------------------------------------- message state --

def message_context_get(user_id: int, message_id: int, context_type):
    if backend.is_rust():
        rust = backend.rust()
        try:
            return _message_row(
                rust.message_context_get(
                    user_id, message_id, str(context_type)
                )
            )
        except rust.NotFound:
            return None
    res = MessageContextState.build_from_fields(
        user_id=user_id, message_id=message_id, context_type=context_type
    ).safe_get()
    return None if res.is_err() else _message_row(res.unwrap())


def message_context_get_for_message(user_id: int, message_id: int):
    if backend.is_rust():
        rust = backend.rust()
        try:
            return _message_row(
                rust.message_context_get_for_message(user_id, message_id)
            )
        except rust.NotFound:
            return None
    res = MessageContextState.build_from_fields(
        user_id=user_id, message_id=message_id
    ).safe_get()
    return None if res.is_err() else _message_row(res.unwrap())


def message_context_save_state(user_id: int, message_id: int, context_type, state_json: str):
    """`SerializableMessageContext.save_state()` (no other-type cleanup)."""
    if backend.is_rust():
        return _message_row(
            backend.rust().message_context_save_state(
                user_id, message_id, str(context_type), state_json
            )
        )
    with db.atomic():
        row, _ = MessageContextState.get_or_create(
            user=user_id,
            message_id=message_id,
            context_type=str(context_type),
            defaults={"state": state_json, "last_updated_at": _now()},
        )
        row.state = state_json
        row.last_updated_at = _now()
        row.save()
        return _message_row(row)


def message_context_delete(user_id: int, message_id: int, context_type) -> bool:
    if backend.is_rust():
        return backend.rust().message_context_delete(
            user_id, message_id, str(context_type)
        )
    with db.atomic():
        res = MessageContextState.build_from_fields(
            user_id=user_id, message_id=message_id, context_type=context_type
        ).safe_get()
        if res.is_err():
            return False
        res.unwrap().delete_instance()
        return True


def message_context_delete_row(context_id: int) -> bool:
    if backend.is_rust():
        return backend.rust().message_context_delete_by_id(context_id)
    return MessageContextState.delete().where(
        MessageContextState.id == context_id
    ).execute() > 0


def prune_expired_message_contexts() -> None:
    if backend.is_rust():
        return backend.rust().prune_expired_message_contexts()
    cutoff = _now() - DELETE_CONTEXTS_BACKLOG
    MessageContextState.delete().where(
        MessageContextState.last_updated_at < cutoff
    ).execute()
