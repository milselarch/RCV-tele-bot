"""
Chat + username whitelists (`chatwhitelist`, `usernamewhitelist`).

A chat whitelist entry grants every member of that group the right to
register for the poll; a username whitelist entry pre-approves one person and
is "claimed" (its `user_id` linked) the first time they register.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from database import backend


@dataclass
class UsernameWhitelistRow(object):
    """
    Immutable snapshot of a `usernamewhitelist` row.

    `user_id` is `None` for an entry nobody has claimed yet.
    """

    id: int
    poll_id: int
    user_id: Optional[int]
    username: str

    @classmethod
    def from_row(cls, row) -> UsernameWhitelistRow:
        if isinstance(row, cls):
            return row
        return cls(
            id=row.id,
            poll_id=row.poll_id,
            user_id=row.user_id,
            username=row.username,
        )


def chat_whitelist_get_or_create(poll_id: int, chat_id: int):
    """
    Whitelist the chat for the poll -> `(row, created)`.
    """
    return backend.rust().chat_whitelist_get_or_create(
        poll_id=poll_id, chat_id=chat_id
    )


def chat_whitelist_is_whitelisted(poll_id: int, chat_id: int) -> bool:
    """
    Whether users may register for the poll from this chat.
    """
    return backend.rust().chat_whitelist_is_whitelisted(
        poll_id=poll_id, chat_id=chat_id
    )


def chat_whitelist_get(poll_id: int, chat_id: int):
    """
    None when the chat is not whitelisted for the poll.
    """
    rust = backend.rust()
    try:
        return rust.chat_whitelist_get(poll_id=poll_id, chat_id=chat_id)
    except backend.NotFound:
        return None


def chat_whitelist_delete(poll_id: int, chat_id: int) -> bool:
    """
    Remove the chat from the poll's whitelist; True if a row was removed.
    """
    return backend.rust().chat_whitelist_delete(
        poll_id=poll_id, chat_id=chat_id
    )


def chat_whitelist_batch_insert(poll_id: int, chat_ids) -> None:
    """
    Whitelist several chats at once; duplicate pairs abort the batch.
    """
    chat_ids = list(chat_ids)
    return backend.rust().chat_whitelist_batch_insert(
        poll_id=poll_id, chat_ids=chat_ids
    )


def username_whitelist_batch_insert(poll_id: int, rows) -> None:
    """
    Pre-approve several usernames at once.

    `rows` is a sequence of `(username, user_id_or_None)`; a `None` user id
    means "not claimed yet".
    """
    rows = [(str(name), user_id) for name, user_id in rows]
    return backend.rust().username_whitelist_batch_insert(
        poll_id=poll_id, rows=rows
    )


def username_whitelist_usernames_for_poll(poll_id: int):
    """
    Every whitelisted username for the poll, ordered by row id.
    """
    return backend.rust().username_whitelist_usernames_for_poll(
        poll_id=poll_id
    )


def username_whitelist_rows_for_poll(poll_id: int) -> list:
    """
    Every entry for the poll, ordered by row id.
    """
    return [
        UsernameWhitelistRow.from_row(row)
        for row in backend.rust().username_whitelist_rows_for_poll(
            poll_id=poll_id
        )
    ]


def username_whitelist_get(
    poll_id: int, username: str
) -> Optional[UsernameWhitelistRow]:
    """
    The poll's entry for this username; None when there is none.
    """
    rust = backend.rust()
    try:
        return UsernameWhitelistRow.from_row(
            rust.username_whitelist_get(poll_id=poll_id, username=username)
        )
    except backend.NotFound:
        return None


def username_whitelist_get_or_create(
    poll_id: int, username: str
) -> tuple:
    """
    Resolve (creating an unlinked entry if needed) -> `(row, created)`.
    """
    row, created = backend.rust().username_whitelist_get_or_create(
        poll_id=poll_id, username=username
    )
    return UsernameWhitelistRow.from_row(row), created


def username_whitelist_set_user_id(
    entry_id: int, user_id: int
) -> UsernameWhitelistRow:
    """
    Claim a whitelist entry for a user (links `usernamewhitelist.user_id`).
    """
    return UsernameWhitelistRow.from_row(
        backend.rust().username_whitelist_set_user_id(
            entry_id=entry_id, user_id=user_id
        )
    )
