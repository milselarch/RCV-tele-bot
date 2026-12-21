"""Users.

Ports of the `Users` peewee call sites migrated in phase 3 of the rcv_db
port (`docs/rcv_db_port_plan.md`): `tele_helpers.py` (middleware), `webapp.py`
and the `bot.py` / `poll_service.py` account lookups, admin user creation,
soft deletion, account deletion and the deleted-user prune.

Rows come back as `UserRow`: a backend-neutral snapshot that exposes the small
slice of the peewee model's interface the handlers actually use
(`get_user_id`, `get_tele_id`, `is_deleted`, `get_subscription_tier`). That
keeps `update.user` usable by every handler regardless of the backend, which
matters because `ModifiedTeleUpdate.user` flows into code that is not migrated
yet.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable, List, Optional, Sequence

from result import Err, Ok, Result

from database import backend
from database.database import Users
from database.db_helpers import UserID
from database.subscription_tiers import SubscriptionTiers


@dataclass
class UserRow:
    """Immutable snapshot of a `users` row (peewee or rust)."""

    id: int
    tele_id: int
    username: Optional[str]
    credits: int
    subscription_tier: int
    deleted_at: Optional[datetime]

    @classmethod
    def from_row(cls, row) -> "UserRow":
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
        """`Polls.get_owned_polls(self.get_user_id())` (any backend)."""
        from database.api import polls

        return polls.poll_owned_polls(self.id)


def _row(row) -> UserRow:
    """Backend-neutral row snapshot (peewee model or rust `User`)."""
    return UserRow.from_row(row)


def user_get_by_tele_id(tele_id: int) -> UserRow:
    """`Users.build_from_fields(tele_id=...).get()`.

    Raises `Users.DoesNotExist` when there is no such user.
    """
    if backend.is_rust():
        rust = backend.rust()
        try:
            return _row(rust.users_get_by_tele_id(tele_id))
        except rust.NotFound as e:
            raise Users.DoesNotExist(tele_id) from e
    return _row(Users.build_from_fields(tele_id=tele_id).get())


def user_safe_get_by_tele_id(
    tele_id: int,
) -> Result[UserRow, "Users.DoesNotExist"]:
    """`Users.get_from_tele_id` — the `Result`-returning variant."""
    try:
        return Ok(user_get_by_tele_id(tele_id))
    except Users.DoesNotExist as e:
        return Err(e)


def user_get_by_id(user_id: int) -> UserRow:
    """`Users.build_from_fields(user_id=...).get()`; raises `DoesNotExist`."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return _row(rust.users_get_by_id(user_id))
        except rust.NotFound as e:
            raise Users.DoesNotExist(user_id) from e
    return _row(Users.build_from_fields(user_id=user_id).get())


# `get_by_user_id` reads better at some call sites.
user_get = user_get_by_id


def user_select(
    tele_id: Optional[int] = None,
    username: Optional[str] = None,
) -> List[UserRow]:
    """`Users.build_from_fields(tele_id=..., username=...).select()`.

    Unspecified fields are not filtered on.
    """
    if backend.is_rust():
        return [
            _row(row)
            for row in backend.rust().users_select(
                tele_id=tele_id, username=username
            )
        ]
    conditions = []
    if tele_id is not None:
        conditions.append(Users.tele_id == tele_id)
    if username is not None:
        conditions.append(Users.username == username)
    query = Users.select()
    if conditions:
        query = query.where(*conditions)
    return [_row(row) for row in query]


def user_select_by_username(username: str) -> List[UserRow]:
    """Every user carrying this username (the index is not unique)."""
    if backend.is_rust():
        rust = backend.rust()
        return [_row(row) for row in rust.users_select_by_username(username)]
    return [
        _row(row)
        for row in Users.select().where(Users.username == username)
    ]


def user_get_or_none_by_tele_id(tele_id: int) -> Optional[UserRow]:
    """`user_get_by_tele_id` with peewee's `DoesNotExist` folded into `None`."""
    try:
        return user_get_by_tele_id(tele_id)
    except Users.DoesNotExist:
        return None


def user_ids_for_tele_ids(tele_ids: Sequence[int]) -> List[int]:
    """Database ids of the users with these telegram ids.

    One `tele_id IN (...)` statement in both backends; telegram ids that have
    no row are simply absent from the result, so the caller must compare
    lengths if it needs "every id resolved".
    """
    tele_ids = [int(tele_id) for tele_id in tele_ids]
    if not tele_ids:
        return []
    if backend.is_rust():
        return [row.id for row in backend.rust().users_select_by_tele_ids(
            tele_ids
        )]
    query = Users.tele_id.in_(tele_ids)
    return [user.id for user in Users.select().where(query)]


def user_get_or_create(
    tele_id: int,
    username: Optional[str] = None,
) -> tuple[UserRow, bool]:
    """`Users.build_from_fields(tele_id=..., username=...).get_or_create()`.

    Like peewee, an existing row is returned untouched (`created=False`) even
    when the supplied username differs.
    """
    if backend.is_rust():
        rust = backend.rust()
        try:
            row, created = rust.users_get_or_create_by_tele_id(
                tele_id, username
            )
        except rust.NotFound as e:  # pragma: no cover - defensive
            raise Users.DoesNotExist(tele_id) from e
        return _row(row), created
    # Keyed on tele_id alone (the unique column), then create on miss.
    # `BoundRowFields.get_or_create` would instead match on every supplied
    # field and blow up on a duplicate key when an existing user carries a
    # different username, while every caller expects "existing row wins".
    try:
        return _row(Users.build_from_fields(tele_id=tele_id).get()), False
    except Users.DoesNotExist:
        return user_create(tele_id, username), True


def user_create(tele_id: int, username: Optional[str] = None) -> UserRow:
    """`Users.build_from_fields(...).create()` (used by tests/helpers)."""
    if backend.is_rust():
        return _row(backend.rust().users_create(tele_id, username))
    fields = {'tele_id': tele_id}
    if username is not None:
        fields['username'] = username
    return _row(Users.build_from_fields(**fields).create())


def user_upsert_username(tele_id: int, username: str) -> UserRow:
    """`insert().on_conflict(preserve=[tele_id], update={username})`.

    A single `INSERT ... ON DUPLICATE KEY UPDATE username = ?`, so there is no
    read-then-write window. This is both `bot.py` admin sites (the second one
    passes `preserve=[Users.id]`, which is equivalent on MySQL).
    """
    if backend.is_rust():
        return _row(backend.rust().users_upsert_username(tele_id, username))
    Users.build_from_fields(
        tele_id=tele_id, username=username
    ).insert().on_conflict(
        preserve=[Users.tele_id],
        update={Users.username: username}
    ).execute()
    return user_get_by_tele_id(tele_id)


def user_update(user_id: int, **fields) -> UserRow:
    """Partial update. `None` values mean "leave unchanged", except for the
    nullable columns where the caller has to be explicit (see below)."""
    if backend.is_rust():
        return _row(backend.rust().users_update(user_id, **fields))
    unknown = set(fields) - {
        'username', 'credits', 'subscription_tier', 'deleted_at'
    }
    if unknown:
        raise TypeError(f'unexpected user fields: {sorted(unknown)}')
    user = Users.build_from_fields(user_id=user_id).get()
    for key, value in fields.items():
        setattr(user, key, value)
    user.save()
    return _row(user)


def user_set_username(user_id: int, username: str) -> UserRow:
    """`user.username = username; user.save()`."""
    return user_update(user_id, username=username)


def user_soft_delete(
    user_id: int, when: Optional[datetime] = None
) -> UserRow:
    """`user.deleted_at = now(); user.save()` — the `/delete` scheduling step."""
    return user_update(user_id, deleted_at=when or datetime.now())


def user_delete_account(
    user, logger: Optional[logging.Logger] = None
) -> None:
    """`Users.delete_account(logger)` — hard delete, one transaction.

    Deletes the user's polls, unlinks (closed polls) or drops + counts
    (open polls) their registrations, unlinks username-whitelist rows and
    finally removes the user row.
    """
    user_id = user.id if isinstance(user, UserRow) else user.get_user_id()
    tele_id = (
        user.tele_id if isinstance(user, UserRow) else user.get_tele_id()
    )
    if backend.is_rust():
        if logger is not None:
            logger.warning(
                f'Deleting user #{user_id} with tele_id #{tele_id}'
            )
        backend.rust().users_delete_account(tele_id)
        if logger is not None:
            logger.warning(
                f'Deleted user #{user_id} with tele_id #{tele_id}'
            )
        return None
    if logger is None:
        # the peewee implementation logs through this logger
        logger = logging.getLogger(__name__)
    return Users.build_from_fields(user_id=user_id).get().delete_account(
        logger
    )


def user_prune_deleted_users(
    logger: Optional[logging.Logger] = None,
) -> Iterable[UserRow]:
    """`Users.prune_deleted_users(logger)` — purge the deletion backlog."""
    if backend.is_rust():
        rows = [_row(row) for row in backend.rust().users_prune_deleted_users()]
        if logger is not None:
            for row in rows:
                logger.warning(
                    f'Deleted user #{row.id} with tele_id #{row.tele_id}'
                )
        return rows
    if logger is None:
        logger = logging.getLogger(__name__)
    Users.prune_deleted_users(logger)
    return []


def user_batch_insert(rows) -> None:
    """`Users.batch_insert([...]).execute()` — the one `on_conflict_ignore`
    batch insert in the python codebase.

    `rows` is a sequence of `(tele_id, username_or_None)`.
    """
    rows = [(int(tele_id), username) for tele_id, username in rows]
    if backend.is_rust():
        return backend.rust().users_batch_insert(rows)
    bound = [
        Users.build_from_fields(tele_id=tele_id, username=username)
        for tele_id, username in rows
    ]
    return Users.batch_insert(bound).on_conflict_ignore().execute()
