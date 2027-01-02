from __future__ import annotations

import dataclasses
from enum import StrEnum

from typing import Sequence
from result import Err, Ok, Result
from telegram import Message

from database import UserID
from database import api as _api
from database.api.contexts import MessageContextRow, UnknownContextType
from database.api.users import UserRow
from database.chat_context import (
    SerializableMessageContext, MessageContextStateTypes
)
from helpers.constants import BLANK_ID
from helpers.contexts import BaseVoteContext
from tele_helpers import ModifiedTeleUpdate


@dataclasses.dataclass
class ExtractedMessageContext(object):
    user: UserRow
    message_context: MessageContextRow
    context_type: MessageContextStateTypes


class ExtractMessageContextErrors(StrEnum):
    NO_MESSAGE_CONTEXT = "NO_MESSAGE_CONTEXT"
    LOAD_FAILED = "LOAD_FAILED"


def extract_message_context(
    update: ModifiedTeleUpdate
) -> Result[ExtractedMessageContext, ExtractMessageContextErrors]:
    query = update.callback_query
    message_id = query.message.message_id
    user_entry: UserRow = update.user

    try:
        message_context = _api.contexts.message_context_get_for_message(
            user_entry.get_user_id(), message_id
        )
    except UnknownContextType as e:
        # a stored context type this version cannot read: drop the row so a
        # later click starts a fresh vote prompt
        _api.contexts.message_context_delete_row(e.context_id)
        return Err(ExtractMessageContextErrors.LOAD_FAILED)

    if message_context is None:
        return Err(ExtractMessageContextErrors.NO_MESSAGE_CONTEXT)

    return Ok(ExtractedMessageContext(
        user=user_entry, message_context=message_context,
        context_type=message_context.context_type
    ))


class VoteMessageContext(SerializableMessageContext, BaseVoteContext):
    message_id: int

    def __init__(
        self, poll_id: int, rankings: Sequence[int] = (), **kwargs
    ):
        # TODO: type hint the input params somehow?
        super().__init__(poll_id=poll_id, rankings=list(rankings), **kwargs)

    def get_user_id(self) -> UserID:
        return UserID(self.user_id)

    def get_message_id(self) -> int:
        return self.message_id

    def get_context_type(self) -> MessageContextStateTypes:
        return MessageContextStateTypes.VOTE
