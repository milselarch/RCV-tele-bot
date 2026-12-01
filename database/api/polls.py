"""Polls (`database/database.py::Polls`).

Phase 4 of the rcv_db port (``docs/rcv_db_port_plan.md``). Every function has
both implementations — peewee and the rust bridge — so call sites can move over
one at a time behind `RCV_DB_BACKEND`.

Rows come back as `PollRow` / `PollMetadataRow`, backend-neutral snapshots that
expose the slice of the peewee model the handlers use (`desc` / `question`,
`closed`, `num_active_voters`, `get_creator_id`, ...). They are not live ORM
objects: nothing lazy-loads and nothing can be `save()`d by accident.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import List, Optional, Sequence

from result import Err, Ok, Result

from database import backend, db
from database.database import PollMetadata, Polls, PollWinners
from database.db_helpers import UserID

#: Columns of a `polls` row, in the order the rust bridge exposes them.
_POLL_FIELDS = (
    "id",
    "desc",
    "close_time",
    "open_time",
    "closed",
    "open_registration",
    "auto_refill",
    "creator_id",
    "max_voters",
    "num_voters",
    "num_votes",
    "deleted_voters",
    "vote_algorithm",
)

#: Columns a caller may change through `poll_update`.
_UPDATABLE = {
    "desc",
    "close_time",
    "closed",
    "vote_algorithm",
    "open_registration",
    "auto_refill",
    "max_voters",
    "num_voters",
    "num_votes",
    "deleted_voters",
}


@dataclass
class PollRow:
    """Immutable snapshot of a `polls` row (peewee or rust)."""

    id: int
    desc: str
    close_time: datetime.datetime
    open_time: datetime.datetime
    closed: bool
    open_registration: bool
    auto_refill: bool
    creator_id: int
    max_voters: int
    num_voters: int
    num_votes: int
    deleted_voters: int
    vote_algorithm: int

    @classmethod
    def from_row(cls, row) -> "PollRow":
        if isinstance(row, cls):
            return row
        return cls(**{field: getattr(row, field) for field in _POLL_FIELDS})

    # -- the peewee model interface the handlers actually use ----------------

    @property
    def question(self) -> str:
        """peewee stores the question in `desc`; `question` reads better."""
        return self.desc

    @property
    def num_active_voters(self) -> int:
        """`num_voters - deleted_voters` (peewee `Polls.num_active_voters`)."""
        return self.num_voters - self.deleted_voters

    def get_creator_id(self) -> UserID:
        return UserID(self.creator_id)

    def get_creator(self):
        """`poll.get_creator()` — the creator's account row."""
        from database.api import users

        return users.user_get_by_id(self.creator_id)

    def get_user_id(self) -> UserID:
        """Lets a poll stand in for its owner in the whitelist helpers."""
        return self.get_creator_id()


@dataclass
class PollMetadataRow:
    """Read-only poll summary.

    Mirrors peewee's `PollMetadata`, except that the raw counter is spelled
    `num_voters` instead of `_num_voters` (the rust row exposes it publicly,
    and `num_active_voters` is the number call sites actually want).
    """

    id: int
    question: str
    num_voters: int
    num_deleted: int
    num_votes: int
    max_voters: int
    open_registration: bool
    closed: bool
    close_time: Optional[datetime.datetime]
    open_time: Optional[datetime.datetime]

    @property
    def num_active_voters(self) -> int:
        return self.num_voters - self.num_deleted

    @classmethod
    def from_row(cls, meta) -> "PollMetadataRow":
        if isinstance(meta, cls):
            return meta
        if isinstance(meta, PollMetadata):
            # peewee's dataclass does not carry the timestamps.
            return cls(
                id=meta.id,
                question=meta.question,
                num_voters=meta._num_voters,
                num_deleted=meta.num_deleted,
                num_votes=meta.num_votes,
                max_voters=meta.max_voters,
                open_registration=meta.open_registration,
                closed=meta.closed,
                close_time=None,
                open_time=None,
            )
        return cls(
            id=meta.id,
            question=meta.question,
            num_voters=meta.num_voters,
            num_deleted=meta.num_deleted,
            num_votes=meta.num_votes,
            max_voters=meta.max_voters,
            open_registration=meta.open_registration,
            closed=meta.closed,
            close_time=meta.close_time,
            open_time=meta.open_time,
        )


def _rust_poll_row(poll_id: int, fn_name: str, *args, **kwargs) -> PollRow:
    """Call a rust write that returns the updated poll.

    The bridge surfaces a missing row as `rcv_db_py.NotFound`; the peewee
    branch raises `Polls.DoesNotExist` there, so normalise it.
    """
    rust = backend.rust()
    try:
        fn = getattr(rust, fn_name)
        return PollRow.from_row(fn(poll_id, *args, **kwargs))
    except rust.NotFound as e:
        raise Polls.DoesNotExist(poll_id) from e


# ------------------------------------------------------------------- reads --

def poll_get(poll_id: int) -> PollRow:
    """`Polls.build_from_fields(poll_id=...).get()`; raises `DoesNotExist`."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return PollRow.from_row(rust.polls_get(poll_id))
        except rust.NotFound as e:
            raise Polls.DoesNotExist(poll_id) from e
    return PollRow.from_row(Polls.build_from_fields(poll_id=poll_id).get())


def poll_get_or_none(poll_id: int) -> Optional[PollRow]:
    """`Polls.get_or_none(Polls.id == poll_id)`."""
    try:
        return poll_get(poll_id)
    except Polls.DoesNotExist:
        return None


def poll_get_or_none_by_creator(
    poll_id: int, creator_id: int
) -> Optional[PollRow]:
    """`Polls.get_or_none((id == poll_id) & (creator == creator_id))`."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return PollRow.from_row(
                rust.polls_get_as_creator(poll_id, creator_id)
            )
        except rust.NotFound:
            return None
    row = (
        Polls.select()
        .where((Polls.id == poll_id) & (Polls.creator == creator_id))
        .first()
    )
    return None if row is None else PollRow.from_row(row)


def poll_get_is_closed(poll_id: int) -> Result[bool, None]:
    """`Polls.get_is_closed`: `Err(None)` when the poll does not exist."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return Ok(rust.polls_get_is_closed(poll_id))
        except rust.NotFound:
            return Err(None)
    res = Polls.get_is_closed(poll_id)
    if res.is_err():
        return Err(None)
    return Ok(res.unwrap())


def poll_get_as_creator(
    poll_id: int, user_id: int
) -> Result[PollRow, "Polls.DoesNotExist"]:
    """`Polls.get_as_creator` — ownership-checked read."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return Ok(
                PollRow.from_row(rust.polls_get_as_creator(poll_id, user_id))
            )
        except rust.NotFound:
            return Err(Polls.DoesNotExist(poll_id))
    res = Polls.get_as_creator(poll_id, UserID(user_id))
    if res.is_err():
        return Err(Polls.DoesNotExist(poll_id))
    return Ok(PollRow.from_row(res.unwrap()))


def poll_read_poll_metadata(poll_id: int) -> PollMetadataRow:
    """`Polls.read_poll_metadata`; raises `Polls.DoesNotExist`."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return PollMetadataRow.from_row(
                rust.polls_read_poll_metadata(poll_id)
            )
        except rust.NotFound as e:
            raise Polls.DoesNotExist(poll_id) from e
    return PollMetadataRow.from_row(Polls.read_poll_metadata(poll_id))


def poll_owned_polls(user_id: int) -> List[PollRow]:
    """`Polls.get_owned_polls(user_id)`."""
    if backend.is_rust():
        return [
            PollRow.from_row(row)
            for row in backend.rust().polls_owned_polls(user_id)
        ]
    return [
        PollRow.from_row(row)
        for row in Polls.get_owned_polls(UserID(user_id))
    ]


def poll_count_polls_created(user_id: int) -> int:
    """`Polls.count_polls_created(user_id)`."""
    if backend.is_rust():
        return backend.rust().polls_count_polls_created(user_id)
    return Polls.count_polls_created(UserID(user_id))


# ------------------------------------------------------------------ writes --

def poll_create(
    desc: str,
    creator_id: int,
    close_time: datetime.datetime,
    open_time: Optional[datetime.datetime] = None,
    vote_algorithm: int = 0,
    open_registration: bool = False,
    max_voters: int = 10,
    auto_refill: bool = False,
    num_voters: int = 0,
) -> PollRow:
    """Create a poll with the production defaults (`closed = False`, counters
    at 0 unless `num_voters` is given).

    `close_time` is required because `polls.close_time` is `NOT NULL` without a
    server-side default and `Polls.build_from_fields` cannot express it — the
    peewee branch therefore writes the row explicitly rather than going through
    the old helper (findings §1 in ``docs/rcv_db_port_plan.md``).
    """
    open_time = open_time or backend.now()
    if backend.is_rust():
        return PollRow.from_row(
            backend.rust().polls_create(
                desc,
                creator_id,
                open_time,
                close_time,
                vote_algorithm=vote_algorithm,
                open_registration=open_registration,
                max_voters=max_voters,
                auto_refill=auto_refill,
                num_voters=num_voters,
            )
        )
    poll_id = Polls.insert(
        desc=desc,
        creator=creator_id,
        open_time=open_time,
        close_time=close_time,
        closed=False,
        vote_algorithm=vote_algorithm,
        open_registration=open_registration,
        auto_refill=auto_refill,
        max_voters=max_voters,
        num_voters=num_voters,
        num_votes=0,
        deleted_voters=0,
    ).execute()
    return poll_get(poll_id)


def poll_create_many(rows: Sequence[Sequence]) -> int:
    """Batch-create polls.

    Each row is `(desc, creator_id, open_time, close_time, vote_algorithm,
    open_registration, max_voters, auto_refill)` — one multi-row statement in
    both backends. Returns the number of rows written.
    """
    rows = [tuple(row) for row in rows]
    if not rows:
        return 0
    if backend.is_rust():
        return backend.rust().polls_create_many(rows)
    entries = [
        {
            "desc": desc,
            "creator": creator_id,
            "open_time": open_time,
            "close_time": close_time,
            "closed": False,
            "vote_algorithm": vote_algorithm,
            "open_registration": open_registration,
            "auto_refill": auto_refill,
            "max_voters": max_voters,
            "num_voters": 0,
            "num_votes": 0,
            "deleted_voters": 0,
        }
        for (
            desc,
            creator_id,
            open_time,
            close_time,
            vote_algorithm,
            open_registration,
            max_voters,
            auto_refill,
        ) in rows
    ]
    with db.atomic():
        Polls.insert_many(entries).execute()
    return len(entries)


def poll_update(poll_id: int, **fields) -> PollRow:
    """Partial update: only the supplied columns are written.

    Unlike the pre-port `user.save()` style this never reads the row first, so
    two concurrent updates cannot clobber each other's columns.
    """
    unknown = set(fields) - _UPDATABLE
    if unknown:
        raise TypeError(f"unexpected poll fields: {sorted(unknown)}")
    if backend.is_rust():
        return _rust_poll_row(poll_id, "polls_update", **fields)
    if not fields:
        return poll_get(poll_id)
    updated = Polls.update(**fields).where(Polls.id == poll_id).execute()
    if updated == 0:
        raise Polls.DoesNotExist(poll_id)
    return poll_get(poll_id)


def poll_set_closed(poll_id: int, closed: bool) -> PollRow:
    """`Polls.update(closed=...).where(id == poll_id)`, single statement."""
    if backend.is_rust():
        return _rust_poll_row(poll_id, "polls_set_closed", closed=closed)
    return poll_update(poll_id, closed=closed)


def poll_set_poll_status(poll_id: int, closed: bool) -> PollRow:
    """`bot.py::_set_poll_status` — flip `closed` and discard the cached
    winner in one transaction: a reopened poll must not serve a stale
    tally."""
    if backend.is_rust():
        return _rust_poll_row(
            poll_id, "polls_set_poll_status", closed=closed
        )
    with db.atomic():
        PollWinners.delete().where(PollWinners.poll == poll_id).execute()
        updated = (
            Polls.update(closed=closed).where(Polls.id == poll_id).execute()
        )
        if updated == 0:
            raise Polls.DoesNotExist(poll_id)
    return poll_get(poll_id)


def poll_bump_num_voters(poll_id: int) -> None:
    """`Polls.update(num_voters=Polls.num_voters + 1)`, no read/write race."""
    if backend.is_rust():
        return backend.rust().polls_bump_num_voters(poll_id)
    Polls.update(num_voters=Polls.num_voters + 1).where(
        Polls.id == poll_id
    ).execute()


def poll_bump_num_votes(poll_id: int) -> None:
    if backend.is_rust():
        return backend.rust().polls_bump_num_votes(poll_id)
    Polls.update(num_votes=Polls.num_votes + 1).where(
        Polls.id == poll_id
    ).execute()


def poll_bump_deleted_voters(poll_id: int) -> None:
    if backend.is_rust():
        return backend.rust().polls_bump_deleted_voters(poll_id)
    Polls.update(deleted_voters=Polls.deleted_voters + 1).where(
        Polls.id == poll_id
    ).execute()


def poll_delete_owned(poll_id: int, creator_id: int) -> int:
    """Ownership-checked delete; returns the number of rows removed."""
    if backend.is_rust():
        return backend.rust().polls_delete_owned(poll_id, creator_id)
    return (
        Polls.delete()
        .where((Polls.id == poll_id) & (Polls.creator == creator_id))
        .execute()
    )


def poll_delete(poll_id: int) -> int:
    """Delete by id with **no** ownership check (admin paths)."""
    if backend.is_rust():
        return backend.rust().polls_delete(poll_id)
    return Polls.delete().where(Polls.id == poll_id).execute()


__all__ = [
    "PollRow",
    "PollMetadataRow",
    "poll_get",
    "poll_get_or_none",
    "poll_get_or_none_by_creator",
    "poll_get_is_closed",
    "poll_get_as_creator",
    "poll_read_poll_metadata",
    "poll_owned_polls",
    "poll_count_polls_created",
    "poll_create",
    "poll_create_many",
    "poll_update",
    "poll_set_closed",
    "poll_set_poll_status",
    "poll_bump_num_voters",
    "poll_bump_num_votes",
    "poll_bump_deleted_voters",
    "poll_delete_owned",
    "poll_delete",
]
