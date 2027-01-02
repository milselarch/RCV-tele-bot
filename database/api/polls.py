"""
Polls (`polls`).

Rows come back as `PollRow` / `PollMetadataRow`: immutable snapshots exposing
the slice of the old model the handlers use (`desc` / `question`, `closed`,
`num_active_voters`, `creator_id`, ...). Nothing lazy-loads and nothing can be
`save()`d by accident — writes are the explicit partial updates below.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import List, Optional, Sequence

from result import Err, Ok, Result

from database import backend
from database.errors import DoesNotExist
from database.types import UserID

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


@dataclass(frozen=True)
class PollRow(object):
    """
    One `polls` row.
    """

    id: int
    #: The question: the column is called `desc`.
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
    def from_row(cls, row) -> PollRow:
        if isinstance(row, cls):
            return row
        return cls(**{field: getattr(row, field) for field in _POLL_FIELDS})

    # -- convenience accessors the handlers use -----------------------------

    @property
    def question(self) -> str:
        """
        The column is named `desc`, but it holds the question.
        """
        return self.desc

    @property
    def num_active_voters(self) -> int:
        """
        Registered voters minus the ones that deleted their account.
        """
        return self.num_voters - self.deleted_voters

    def get_creator_id(self) -> UserID:
        return UserID(self.creator_id)

    def get_creator(self):
        """
        The creator's account row.
        """
        from database.api import users

        return users.user_get_by_id(user_id=self.creator_id)

    def get_user_id(self) -> UserID:
        """
        Lets a poll stand in for its owner in the whitelist helpers.
        """
        return self.get_creator_id()


@dataclass
class PollMetadataRow(object):
    """
    Read-only poll summary.

    `num_voters` is the raw counter; `num_active_voters` is what call sites
    actually want (`num_voters` includes voters who deleted their account).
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
    def from_row(cls, meta) -> PollMetadataRow:
        if isinstance(meta, cls):
            return meta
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


# ------------------------------------------------------------------- reads --

def poll_get(poll_id: int) -> PollRow:
    """
    Fetch one poll; raises `DoesNotExist`.
    """
    rust = backend.rust()
    try:
        return PollRow.from_row(rust.polls_get(poll_id=poll_id))
    except backend.NotFound as e:
        raise DoesNotExist(poll_id) from e


def poll_get_or_none(poll_id: int) -> Optional[PollRow]:
    """
    Fetch one poll; None when it does not exist.
    """
    try:
        return poll_get(poll_id)
    except DoesNotExist:
        return None


def poll_get_or_none_by_creator(
    poll_id: int, creator_id: int
) -> Optional[PollRow]:
    """
    The poll, but only if this user created it; None otherwise.
    """
    rust = backend.rust()
    try:
        return PollRow.from_row(
            rust.polls_get_as_creator(poll_id=poll_id, user_id=creator_id)
        )
    except backend.NotFound:
        return None


def poll_get_is_closed(poll_id: int) -> Result[bool, None]:
    """
    Whether the poll is closed: `Err(None)` when it does not exist.
    """
    rust = backend.rust()
    try:
        return Ok(rust.polls_get_is_closed(poll_id=poll_id))
    except backend.NotFound:
        return Err(None)


def poll_get_as_creator(
    poll_id: int, user_id: int
) -> Result[PollRow, DoesNotExist]:
    """
    Ownership-checked read: `Err(DoesNotExist)` when not the creator.
    """
    rust = backend.rust()
    try:
        return Ok(
            PollRow.from_row(
                rust.polls_get_as_creator(poll_id=poll_id, user_id=user_id)
            )
        )
    except backend.NotFound:
        return Err(DoesNotExist(poll_id))


def poll_read_poll_metadata(poll_id: int) -> PollMetadataRow:
    """
    The poll's display metadata (question, counters, status).

    Raises `DoesNotExist` for a missing poll.
    """
    rust = backend.rust()
    try:
        return PollMetadataRow.from_row(
            rust.polls_read_poll_metadata(poll_id=poll_id)
        )
    except backend.NotFound as e:
        raise DoesNotExist(poll_id) from e


def poll_owned_polls(user_id: int) -> List[PollRow]:
    """
    Every poll the user created, ordered by id.
    """
    return [
        PollRow.from_row(row)
        for row in backend.rust().polls_owned_polls(user_id=user_id)
    ]


def poll_count_polls_created(user_id: int) -> int:
    """
    How many polls the user created (subscription limit check).
    """
    return backend.rust().polls_count_polls_created(user_id=user_id)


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
    """
    Create a poll with the production defaults (`closed = False`, counters
    at 0 unless `num_voters` is given).

    `close_time` is required because `polls.close_time` is `NOT NULL` without a
    server-side default, so it can never be left to a column default.
    """
    open_time = open_time or backend.now()
    return PollRow.from_row(
        backend.rust().polls_create(
            desc=desc,
            creator_id=creator_id,
            open_time=open_time,
            close_time=close_time,
            vote_algorithm=vote_algorithm,
            open_registration=open_registration,
            max_voters=max_voters,
            auto_refill=auto_refill,
            num_voters=num_voters,
        )
    )


def poll_create_many(rows: Sequence[Sequence]) -> int:
    """
    Batch-create polls.

    Each row is `(desc, creator_id, open_time, close_time, vote_algorithm,
    open_registration, max_voters, auto_refill)` — one multi-row statement.
    Returns the number of rows written.
    """
    rows = [tuple(row) for row in rows]
    if not rows:
        return 0
    return backend.rust().polls_create_many(rows=rows)


def poll_update(
    poll_id: int,
    *,
    desc: Optional[str] = None,
    close_time: Optional[datetime.datetime] = None,
    closed: Optional[bool] = None,
    vote_algorithm: Optional[int] = None,
    open_registration: Optional[bool] = None,
    auto_refill: Optional[bool] = None,
    max_voters: Optional[int] = None,
    num_voters: Optional[int] = None,
    num_votes: Optional[int] = None,
    deleted_voters: Optional[int] = None,
) -> PollRow:
    """
    Partial update: `None` leaves that column alone.

    The columns are spelled out (rather than `**fields`) so a typo is a type
    error at the call site: the bridge's `PollUpdate` constructor is generated
    into `rcv_db_py.pyi` with exactly these names.

    Unlike the pre-port `user.save()` style this never reads the row first, so
    two concurrent updates cannot clobber each other's columns.
    """
    rust = backend.rust()
    update = backend.PollUpdate(
        desc=desc,
        close_time=close_time,
        closed=closed,
        vote_algorithm=vote_algorithm,
        open_registration=open_registration,
        auto_refill=auto_refill,
        max_voters=max_voters,
        num_voters=num_voters,
        num_votes=num_votes,
        deleted_voters=deleted_voters,
    )
    try:
        return PollRow.from_row(
            rust.polls_update(poll_id=poll_id, update=update)
        )
    except backend.NotFound as e:
        raise DoesNotExist(poll_id) from e


def poll_set_closed(poll_id: int, closed: bool) -> PollRow:
    """
    Flip only `closed` (single statement, no read-modify-write).
    """
    rust = backend.rust()
    try:
        return PollRow.from_row(
            rust.polls_set_closed(poll_id=poll_id, closed=closed)
        )
    except backend.NotFound as e:
        raise DoesNotExist(poll_id) from e


def poll_set_poll_status(poll_id: int, closed: bool) -> PollRow:
    """
    Flip `closed` and discard the cached winner in one transaction.

    A reopened poll must not serve a stale tally.
    """
    rust = backend.rust()
    try:
        return PollRow.from_row(
            rust.polls_set_poll_status(poll_id=poll_id, closed=closed)
        )
    except backend.NotFound as e:
        raise DoesNotExist(poll_id) from e


def poll_bump_num_voters(poll_id: int) -> None:
    """
    Increment `num_voters` in place (no read-modify-write race).
    """
    return backend.rust().polls_bump_num_voters(poll_id=poll_id)


def poll_bump_num_votes(poll_id: int) -> None:
    """
    Increment `num_votes` in place.
    """
    return backend.rust().polls_bump_num_votes(poll_id=poll_id)


def poll_bump_deleted_voters(poll_id: int) -> None:
    """
    Increment `deleted_voters` in place.
    """
    return backend.rust().polls_bump_deleted_voters(poll_id=poll_id)


def poll_delete_owned(poll_id: int, creator_id: int) -> int:
    """
    Ownership-checked delete; returns the number of rows removed.
    """
    return backend.rust().polls_delete_owned(
        poll_id=poll_id, creator_id=creator_id
    )


def poll_delete(poll_id: int) -> int:
    """
    Delete by id with **no** ownership check (admin paths).
    """
    return backend.rust().polls_delete(poll_id=poll_id)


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
