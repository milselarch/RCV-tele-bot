"""Chat + username whitelists.

Ports of `helpers/chat_contexts.py`, `helpers/chat_context_handlers.py`,
`tele_helpers.py` and the poll-service whitelist lookups.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from database import backend, db
from database.database import ChatWhitelist, UsernameWhitelist


@dataclass
class UsernameWhitelistRow:
    """Immutable snapshot of a `usernamewhitelist` row (peewee or rust).

    `user_id` is `None` for an entry nobody has claimed yet.
    """

    id: int
    poll_id: int
    user_id: Optional[int]
    username: str

    @classmethod
    def from_row(cls, row) -> "UsernameWhitelistRow":
        if isinstance(row, cls):
            return row
        return cls(
            id=row.id,
            poll_id=row.poll_id,
            user_id=row.user_id,
            username=row.username,
        )


def chat_whitelist_get_or_create(poll_id: int, chat_id: int):
    """`ChatWhitelist.build_from_fields(poll_id, chat_id).get_or_create()`."""
    if backend.is_rust():
        return backend.rust().chat_whitelist_get_or_create(poll_id, chat_id)
    return ChatWhitelist.build_from_fields(
        poll_id=poll_id, chat_id=chat_id
    ).get_or_create()


def chat_whitelist_is_whitelisted(poll_id: int, chat_id: int) -> bool:
    if backend.is_rust():
        return backend.rust().chat_whitelist_is_whitelisted(poll_id, chat_id)
    return ChatWhitelist.build_from_fields(
        poll_id=poll_id, chat_id=chat_id
    ).safe_get().is_ok()


def chat_whitelist_get(poll_id: int, chat_id: int):
    """None when the chat is not whitelisted for the poll."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return rust.chat_whitelist_get(poll_id, chat_id)
        except rust.NotFound:
            return None
    res = ChatWhitelist.build_from_fields(
        poll_id=poll_id, chat_id=chat_id
    ).safe_get()
    return None if res.is_err() else res.unwrap()


def chat_whitelist_delete(poll_id: int, chat_id: int) -> bool:
    """`whitelist_row.delete_instance()`."""
    if backend.is_rust():
        return backend.rust().chat_whitelist_delete(poll_id, chat_id)
    res = ChatWhitelist.build_from_fields(
        poll_id=poll_id, chat_id=chat_id
    ).safe_get()
    if res.is_err():
        return False
    res.unwrap().delete_instance()
    return True


def chat_whitelist_batch_insert(poll_id: int, chat_ids) -> None:
    """`ChatWhitelist.batch_insert([...]).execute()` — aborts on duplicates."""
    chat_ids = list(chat_ids)
    if backend.is_rust():
        return backend.rust().chat_whitelist_batch_insert(poll_id, chat_ids)
    rows = [
        ChatWhitelist.build_from_fields(poll_id=poll_id, chat_id=chat_id)
        for chat_id in chat_ids
    ]
    return ChatWhitelist.batch_insert(rows).execute()


def username_whitelist_batch_insert(poll_id: int, rows) -> None:
    """`UsernameWhitelist.batch_insert([...]).execute()`.

    `rows` is a sequence of `(username, user_id_or_None)`.
    """
    rows = [(str(name), user_id) for name, user_id in rows]
    if backend.is_rust():
        return backend.rust().username_whitelist_batch_insert(poll_id, rows)
    bound = [
        UsernameWhitelist.build_from_fields(
            poll_id=poll_id, username=username, user_id=user_id
        )
        for username, user_id in rows
    ]
    return UsernameWhitelist.batch_insert(bound).execute()


def username_whitelist_usernames_for_poll(poll_id: int):
    if backend.is_rust():
        return backend.rust().username_whitelist_usernames_for_poll(poll_id)
    return list(
        UsernameWhitelist.select(UsernameWhitelist.username)
        .where(UsernameWhitelist.poll == poll_id)
        .order_by(UsernameWhitelist.id)
        .scalars()
    )


def username_whitelist_rows_for_poll(poll_id: int) -> list:
    """Every entry for the poll, ordered by row id on both backends."""
    if backend.is_rust():
        return [
            UsernameWhitelistRow.from_row(row)
            for row in backend.rust().username_whitelist_rows_for_poll(poll_id)
        ]
    return [
        UsernameWhitelistRow.from_row(row)
        for row in UsernameWhitelist.select()
        .where(UsernameWhitelist.poll == poll_id)
        .order_by(UsernameWhitelist.id)
    ]


def username_whitelist_get(
    poll_id: int, username: str
) -> Optional[UsernameWhitelistRow]:
    """`UsernameWhitelist...where(username, poll).query.get()`; None if absent."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return UsernameWhitelistRow.from_row(
                rust.username_whitelist_get(poll_id, username)
            )
        except rust.NotFound:
            return None
    res = UsernameWhitelist.build_from_fields(
        poll_id=poll_id, username=username
    ).safe_get()
    return None if res.is_err() else UsernameWhitelistRow.from_row(
        res.unwrap()
    )


def username_whitelist_get_or_create(
    poll_id: int, username: str
) -> tuple:
    """Resolve (creating an unlinked entry if needed) -> `(row, created)`."""
    if backend.is_rust():
        row, created = backend.rust().username_whitelist_get_or_create(
            poll_id, username
        )
        return UsernameWhitelistRow.from_row(row), created
    row, created = UsernameWhitelist.build_from_fields(
        poll_id=poll_id, username=username
    ).get_or_create()
    return UsernameWhitelistRow.from_row(row), created


def username_whitelist_set_user_id(
    entry_id: int, user_id: int
) -> UsernameWhitelistRow:
    """`UsernameWhitelist.update(user=user_id).where(id=entry_id)`."""
    if backend.is_rust():
        return UsernameWhitelistRow.from_row(
            backend.rust().username_whitelist_set_user_id(entry_id, user_id)
        )
    with db.atomic():
        UsernameWhitelist.update(user_id=user_id).where(
            UsernameWhitelist.id == entry_id
        ).execute()
        return UsernameWhitelistRow.from_row(
            UsernameWhitelist.get_by_id(entry_id)
        )
