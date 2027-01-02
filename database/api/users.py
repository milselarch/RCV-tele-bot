"""
Users (`users`).

Account lookups (`tele_helpers.py` middleware, `webapp.py`, `bot.py`,
`poll_service.py`), admin user creation, soft deletion, account deletion and
the deleted-user prune.

Rows come back as `UserRow`: an immutable snapshot exposing the slice of the
old model's interface the handlers use (`get_user_id`, `get_tele_id`,
`is_deleted`, `get_subscription_tier`). `ModifiedTeleUpdate.user` is a
`UserRow`, so every handler reads accounts the same way.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, List, Optional, Sequence

from result import Err, Ok, Result

from database import backend
from database.errors import DoesNotExist
from database.subscription_tiers import SubscriptionTiers
from database.types import UserID


@dataclass
class UserRow(object):
    """
    Immutable snapshot of a `users` row.
    """

    id: int
    tele_id: int
    username: Optional[str]
    credits: int
    subscription_tier: int
    deleted_at: Optional[datetime]

    @classmethod
    def from_row(cls, row) -> UserRow:
        if isinstance(row, cls):
            return row
        return cls(
            id=row.id,
            tele_id=row.tele_id,
            username=row.username,
            credits=row.credits,
            subscription_tier=row.subscription_tier,
            deleted_at=row.deleted_at,
        )

    def get_user_id(self) -> UserID:
        return UserID(self.id)

    def get_tele_id(self) -> int:
        return int(self.tele_id)

    def is_deleted(self) -> bool:
        return self.deleted_at is not None

    def get_subscription_tier(self) -> Result[SubscriptionTiers, ValueError]:
        try:
            return Ok(SubscriptionTiers(self.subscription_tier))
        except ValueError as e:
            return Err(e)

    def get_owned_polls(self):
        """
        Every poll this account created (oldest first).
        """
        from database.api import polls

        return polls.poll_owned_polls(user_id=self.id)


def _row(row) -> UserRow:
    """
    Normalise a bridge row into a `UserRow`.
    """
    return UserRow.from_row(row)


def user_get_by_tele_id(tele_id: int) -> UserRow:
    """
    The account behind a telegram id.

    Raises `DoesNotExist` when the user has never started the bot.
    """
    rust = backend.rust()
    try:
        return _row(rust.users_get_by_tele_id(tele_id=tele_id))
    except backend.NotFound as e:
        raise DoesNotExist(tele_id) from e


def user_safe_get_by_tele_id(
    tele_id: int,
) -> Result[UserRow, DoesNotExist]:
    """
    `user_get_by_tele_id` as a `Result` (the middleware's shape).
    """
    try:
        return Ok(user_get_by_tele_id(tele_id))
    except DoesNotExist as e:
        return Err(e)


def user_get_by_id(user_id: int) -> UserRow:
    """
    The account with this database id; raises `DoesNotExist`.
    """
    rust = backend.rust()
    try:
        return _row(rust.users_get_by_id(user_id=user_id))
    except backend.NotFound as e:
        raise DoesNotExist(user_id) from e


# `get_by_user_id` reads better at some call sites.
user_get = user_get_by_id


def user_select(
    tele_id: Optional[int] = None,
    username: Optional[str] = None,
) -> List[UserRow]:
    """
    Accounts matching the given fields; unspecified fields are ignored.
    """
    return [
        _row(row)
        for row in backend.rust().users_select(
            tele_id=tele_id, username=username
        )
    ]


def user_select_by_username(username: str) -> List[UserRow]:
    """
    Every user carrying this username (the index is not unique).
    """
    rust = backend.rust()
    return [
        _row(row) for row in rust.users_select_by_username(username=username)
    ]


def user_get_or_none_by_tele_id(tele_id: int) -> Optional[UserRow]:
    """
    `user_get_by_tele_id` with `DoesNotExist` folded into `None`.
    """
    try:
        return user_get_by_tele_id(tele_id)
    except DoesNotExist:
        return None


def user_ids_for_tele_ids(tele_ids: Sequence[int]) -> List[int]:
    """
    Database ids of the users with these telegram ids.

    One `tele_id IN (...)` statement; telegram ids that have no row are simply
    absent from the result, so the caller must compare lengths if it needs
    "every id resolved".
    """
    tele_ids = [int(tele_id) for tele_id in tele_ids]
    if not tele_ids:
        return []
    return [
        row.id
        for row in backend.rust().users_select_by_tele_ids(tele_ids=tele_ids)
    ]


def user_get_or_create(
    tele_id: int,
    username: Optional[str] = None,
) -> tuple[UserRow, bool]:
    """
    Resolve an account by telegram id, creating it on first contact.

    Keyed on `tele_id` alone: an existing row is returned untouched
    (`created=False`) even when the supplied username differs, which is what
    the admin "user already exists" path expects.
    """
    rust = backend.rust()
    row, created = rust.users_get_or_create_by_tele_id(
        tele_id=tele_id, username=username
    )
    return _row(row), created


def user_create(tele_id: int, username: Optional[str] = None) -> UserRow:
    """
    Insert an account directly (tests / admin tooling).
    """
    return _row(
        backend.rust().users_create(tele_id=tele_id, username=username)
    )


def user_upsert_username(tele_id: int, username: str) -> UserRow:
    """
    Create the account or set its username.

    A single `INSERT ... ON DUPLICATE KEY UPDATE username = ?`, so there is no
    read-then-write window.
    """
    return _row(
        backend.rust().users_upsert_username(
            tele_id=tele_id, username=username
        )
    )


#: Set a nullable column to SQL `NULL` (`user_update(id, deleted_at=CLEAR)`).
#: `None`, or leaving the argument out, means "don't touch this column".
CLEAR = backend.CLEAR


def user_update(
    user_id: int,
    *,
    username: Optional[str] | backend.Clear = None,
    credits: Optional[int] = None,
    subscription_tier: Optional[int] = None,
    deleted_at: Optional[datetime] | backend.Clear = None,
) -> UserRow:
    """
    Partial update: `None` leaves that column alone.

    `username` and `deleted_at` are nullable; pass `CLEAR` to set one to SQL
    `NULL` (`user_update(id, deleted_at=CLEAR)`). The columns are spelled out,
    and the bridge's `backend.UserUpdate` is generated with the same names, so
    a typo is a type error rather than a silent no-op.
    """
    return _row(
        backend.rust().users_update(
            user_id=user_id,
            update=backend.UserUpdate(
                username=username,
                credits=credits,
                subscription_tier=subscription_tier,
                deleted_at=deleted_at,
            ),
        )
    )


def user_set_username(user_id: int, username: str) -> UserRow:
    """
    Set the cached username.
    """
    return user_update(user_id, username=username)


def user_soft_delete(
    user_id: int, when: Optional[datetime] = None
) -> UserRow:
    """
    Mark the account for deletion (the `/delete` scheduling step).
    """
    return user_update(user_id, deleted_at=when or datetime.now())


def user_delete_account(
    user, logger: Optional[logging.Logger] = None
) -> None:
    """
    Hard delete the account (one transaction).

    Deletes the user's polls, unlinks (closed polls) or drops + counts
    (open polls) their registrations, unlinks username-whitelist rows and
    finally removes the user row.
    """
    user_id = user.id if isinstance(user, UserRow) else user.get_user_id()
    tele_id = (
        user.tele_id if isinstance(user, UserRow) else user.get_tele_id()
    )
    if logger is not None:
        logger.warning(f'Deleting user #{user_id} with tele_id #{tele_id}')
    backend.rust().users_delete_account(tele_id=tele_id)
    if logger is not None:
        logger.warning(f'Deleted user #{user_id} with tele_id #{tele_id}')


def user_prune_deleted_users(
    logger: Optional[logging.Logger] = None,
) -> Iterable[UserRow]:
    """
    Purge accounts whose deletion grace period has expired.
    """
    rows = [
        _row(row) for row in backend.rust().users_prune_deleted_users()
    ]
    if logger is not None:
        for row in rows:
            logger.warning(
                f'Deleted user #{row.id} with tele_id #{row.tele_id}'
            )
    return rows


def user_batch_insert(rows) -> None:
    """
    Insert several accounts at once, ignoring duplicates.

    `rows` is a sequence of `(tele_id, username_or_None)`.
    """
    rows = [(int(tele_id), username) for tele_id, username in rows]
    return backend.rust().users_batch_insert(rows=rows)
