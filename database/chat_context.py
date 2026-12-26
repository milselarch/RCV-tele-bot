"""
The pydantic payloads stored by the conversation-state tables.

`helpers/chat_contexts.py` (one context per chat) and
`helpers/message_contexts.py` (one per bot message) define concrete models on
top of these bases; the rows themselves live in
`callbackcontextstate` / `messagecontextstate` and are read and written through
`database.api.contexts`.

Nothing here touches the database directly: `save_state()` / `delete_context()`
delegate to the api layer, which keeps the models usable from the handlers
without an ORM object.
"""

from __future__ import annotations

import json
import pydantic

from abc import ABCMeta, abstractmethod
from enum import StrEnum
from typing import TYPE_CHECKING, Type, TypeVar

from result import Result, Ok, Err

from database.types import UserID

if TYPE_CHECKING:
    from database.api.contexts import (
        CallbackContextRow, ContextType, MessageContextRow
    )

P = TypeVar('P', bound=pydantic.BaseModel)


class ChatContextStateTypes(StrEnum):
    POLL_CREATION = "POLL_CREATION"
    INCREASE_MAX_VOTERS = "INCREASE_MAX_VOTERS"
    PAY_SUPPORT = "PAY_SUPPORT"
    CLOSE_POLL = "CLOSE_POLL"
    EDIT_POLL_TITLE = "EDIT_POLL_TITLE"
    VOTE = "VOTE"


class MessageContextStateTypes(StrEnum):
    VOTE = 'VOTE'


class _SerializableContext(pydantic.BaseModel, metaclass=ABCMeta):
    def dump_to_json_str(self) -> str:
        return json.dumps(self.model_dump(mode='json'))

    @abstractmethod
    def get_user_id(self) -> UserID:
        raise NotImplementedError

    @abstractmethod
    def get_context_type(self) -> ContextType:
        raise NotImplementedError

    @classmethod
    def load(
        cls: Type[P], context: CallbackContextRow | MessageContextRow
    ) -> Result[P, ValueError]:
        """
        Parse a stored row back into the model.
        """
        try:
            return Ok(cls.model_validate_json(context.state))
        except ValueError as e:
            return Err(e)


class SerializableChatContext(_SerializableContext, metaclass=ABCMeta):
    @abstractmethod
    def get_chat_id(self) -> int:
        raise NotImplementedError

    def save_state(self):
        """
        Persist this context, replacing the chat's previous one.
        """
        from database import api

        return api.contexts.callback_context_save_state(
            self.get_user_id(), self.get_chat_id(),
            self.get_context_type(), self.dump_to_json_str()
        )

    def delete_context(self, user_id: UserID, chat_id: int) -> bool:
        from database import api

        return api.contexts.callback_context_delete(
            user_id, chat_id, self.get_context_type()
        )


class SerializableMessageContext(_SerializableContext, metaclass=ABCMeta):
    @abstractmethod
    def get_message_id(self) -> int:
        raise NotImplementedError

    def save_state(self):
        """
        Persist this context next to the message's other contexts.
        """
        from database import api

        return api.contexts.message_context_save_state(
            self.get_user_id(), self.get_message_id(),
            self.get_context_type(), self.dump_to_json_str()
        )

    def delete_context(
        self, user_id: UserID, message_id: int
    ) -> bool:
        from database import api

        return api.contexts.message_context_delete(
            user_id, message_id, self.get_context_type()
        )
