from typing import Dict, Callable, Coroutine

from database.api.users import UserRow
from telegram import Update as BaseTeleUpdate
from helpers.commands import Command


class ModifiedTeleUpdate(object):
    def __init__(
        self, update: BaseTeleUpdate, user: UserRow
    ):
        self.update: BaseTeleUpdate = update
        self.user: UserRow = user

    @property
    def callback_query(self):
        return self.update.callback_query

    @property
    def message(self):
        return self.update.message

    @property
    def effective_message(self):
        return self.update.effective_message

    @property
    def pre_checkout_query(self):
        return self.update.pre_checkout_query

    def is_group_chat(self) -> bool:
        return self.update.message.chat.type != 'private'


CommandsMapping = Dict[
    Command, Callable[[ModifiedTeleUpdate, ...], Coroutine]
]