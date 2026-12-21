"""Poll voters / registrations (`database/database.py::PollVoters`).

Phase 4 of the rcv_db port. These are the rows that decide who may vote:
`(poll_id, user_id)` is unique, and a row survives a closed poll even after the
account behind it is deleted (`user_id` becomes `NULL` instead — see
`database/api/users.py`).

`poll_voter_get` keeps the peewee `Result` shape on purpose: `Err` carries the
`DoesNotExist` signal that call sites branch on ("not registered yet, maybe
auto-enrol from the username whitelist"), which is different from an
unexpected database failure.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from peewee import JOIN
from result import Err, Ok, Result

from database import backend, db
from database.api.users import UserRow
from database.database import Polls, PollVoters, Users


@dataclass
class PollVoterRow:
    """Immutable snapshot of a `pollvoters` row (peewee or rust)."""

    id: int
    poll_id: int
    user_id: Optional[int]
    voted: bool

    @classmethod
    def from_row(cls, row) -> "PollVoterRow":
        if isinstance(row, cls):
            return row
        return cls(
            id=row.id,
            poll_id=row.poll_id,
            user_id=row.user_id,
            voted=row.voted,
        )


class VoterLimitReached(Exception):
    """A new registration would push the poll past `max_voters`.

    Not a database error: the caller reports it to the user. Both backends
    raise it *after* undoing the registration, so the pollvoters table never
    keeps a refused row.
    """

    def __init__(self, poll_id: int):
        super().__init__(f'poll {poll_id} is already at max_voters')
        self.poll_id = poll_id


def poll_voter_register(
    poll_id: int,
    user_id: int,
    ignore_voter_limit: bool = False,
    from_whitelist: bool = False,
) -> Tuple[PollVoterRow, bool]:
    """Register a voter, honouring the poll's voter limit.

    The whole `PollService.register_user_id` sequence as one transaction:
    read the poll, get-or-create the registration, refuse (and undo) a *new*
    registration when the poll is already at `max_voters`, and bump
    `polls.num_voters` for a new registration unless it came from the
    username whitelist (which counted the voter when whitelisting).

    Returns `(row, created)`; raises `Polls.DoesNotExist` for a missing poll
    and `VoterLimitReached` for a refused registration.
    """
    if backend.is_rust():
        rust = backend.rust()
        try:
            row, created = rust.poll_voter_register(
                poll_id,
                user_id,
                ignore_voter_limit=ignore_voter_limit,
                from_whitelist=from_whitelist,
            )
        except rust.NotFound as e:
            raise Polls.DoesNotExist(poll_id) from e
        except rust.VoterLimitReached as e:
            raise VoterLimitReached(poll_id) from e
        return PollVoterRow.from_row(row), created

    refused = False
    with db.atomic() as txn:
        poll = Polls.get_or_none(Polls.id == poll_id)
        if poll is None:
            raise Polls.DoesNotExist(poll_id)
        limit_reached = poll.num_active_voters >= poll.max_voters
        if ignore_voter_limit:
            limit_reached = False
        row, created = PollVoters.build_from_fields(
            poll_id=poll_id, user_id=user_id
        ).get_or_create()
        if limit_reached and created:
            # Undo the registration the same way the rust transaction does.
            txn.rollback()
            refused = True
        elif created and not from_whitelist:
            Polls.update(num_voters=Polls.num_voters + 1).where(
                Polls.id == poll_id
            ).execute()
    if refused:
        raise VoterLimitReached(poll_id)
    return PollVoterRow.from_row(row), created


def poll_voter_get_or_create(
    poll_id: int, user_id: int
) -> Tuple[PollVoterRow, bool]:
    """Register a voter if needed -> `(row, created)`.

    peewee filters on both fields (`build_from_fields(...).get_or_create()`),
    the rust bridge uses `ON DUPLICATE KEY UPDATE` on the unique key and
    reports `created` from a pre-insert existence check — so under a genuine
    race both racing callers can see `created=True`. The flag is informational;
    the row they get back is the same one.
    """
    if backend.is_rust():
        row, created = backend.rust().poll_voter_get_or_create(
            poll_id, user_id
        )
        return PollVoterRow.from_row(row), created
    row, created = PollVoters.build_from_fields(
        poll_id=poll_id, user_id=user_id
    ).get_or_create()
    return PollVoterRow.from_row(row), created


def poll_voter_get(
    poll_id: int, user_id: int
) -> Result[PollVoterRow, Optional["PollVoters.DoesNotExist"]]:
    """`PollVoters.get_poll_voter(poll_id, user_id)`.

    `Err(DoesNotExist)` means "not registered"; `Err(None)` is the pre-port
    "query failed" branch, kept so call sites can be moved over unchanged.
    """
    if backend.is_rust():
        rust = backend.rust()
        row = rust.poll_voter_get(poll_id, user_id)
        if row is None:
            return Err(PollVoters.DoesNotExist(poll_id))
        return Ok(PollVoterRow.from_row(row))
    res = PollVoters.get_poll_voter(poll_id, user_id)
    if res.is_err():
        return Err(res.unwrap_err())
    return Ok(PollVoterRow.from_row(res.unwrap()))


def poll_voter_is_voter(poll_id: int, user_id: int) -> bool:
    """`PollVoters.is_poll_voter(poll_id, user_id)`."""
    if backend.is_rust():
        return backend.rust().poll_voter_get(poll_id, user_id) is not None
    return PollVoters.is_poll_voter(poll_id, user_id)


def poll_voters_for_poll(poll_id: int) -> List[PollVoterRow]:
    """All registrations for a poll, ordered by row id on both backends."""
    if backend.is_rust():
        return [
            PollVoterRow.from_row(row)
            for row in backend.rust().poll_voters_for_poll(poll_id)
        ]
    return [
        PollVoterRow.from_row(row)
        for row in PollVoters.select()
        .where(PollVoters.poll == poll_id)
        .order_by(PollVoters.id)
    ]


def poll_voters_with_users(
    poll_id: int,
) -> List[Tuple[PollVoterRow, Optional[UserRow]]]:
    """`bot.py`'s voter list: registrations joined to their accounts.

    The user is `None` when the account was deleted while the poll was closed
    (`pollvoters.user_id` nulled out instead of the row being dropped).
    """
    if backend.is_rust():
        return [
            (
                PollVoterRow.from_row(row.voter),
                None if row.user is None else UserRow.from_row(row.user),
            )
            for row in backend.rust().poll_voters_with_users(poll_id)
        ]
    rows = (
        PollVoters.select(PollVoters, Users)
        .join(
            Users,
            on=(PollVoters.user == Users.id),
            join_type=JOIN.LEFT_OUTER,
        )
        .where(PollVoters.poll == poll_id)
        .order_by(PollVoters.id)
    )
    pairs = []
    for row in rows:
        user = row.user
        pairs.append(
            (
                PollVoterRow.from_row(row),
                None if user is None else UserRow.from_row(user),
            )
        )
    return pairs


def poll_voter_mark_voted(poll_voter_id: int) -> None:
    """`PollVoters.update(voted=True).where(id == poll_voter_id)`."""
    if backend.is_rust():
        return backend.rust().poll_voter_mark_voted(poll_voter_id)
    PollVoters.update(voted=True).where(
        PollVoters.id == poll_voter_id
    ).execute()


def poll_voters_batch_insert(poll_id: int, user_ids: Sequence[int]) -> int:
    """`PollVoters.batch_insert([...]).execute()`.

    Duplicate `(poll_id, user_id)` pairs raise on both backends (only the
    `users` batch insert ignores conflicts).
    """
    user_ids = [int(user_id) for user_id in user_ids]
    if not user_ids:
        return 0
    if backend.is_rust():
        return backend.rust().poll_voters_batch_insert(poll_id, user_ids)
    bound = [
        PollVoters.build_from_fields(poll_id=poll_id, user_id=user_id)
        for user_id in user_ids
    ]
    # peewee's `ModelInsert.execute()` hands back the first inserted primary
    # key rather than the row count, and a batch insert is all-or-nothing, so
    # the submitted length is the count both backends report.
    PollVoters.batch_insert(bound).execute()
    return len(bound)


def poll_has_voted(poll_id: int, user_id: int) -> bool:
    """True if this registration has already cast a vote.

    Unregistered users count as "has not voted" (there is no row to mark), same
    as the pre-port `get_poll_voter(...).unwrap().voted` chain.
    """
    if backend.is_rust():
        return backend.rust().has_voted(poll_id, user_id)
    res = PollVoters.get_poll_voter(poll_id, user_id)
    if res.is_err():
        return False
    return bool(res.unwrap().voted)


__all__ = [
    "PollVoterRow",
    "VoterLimitReached",
    "poll_voter_register",
    "poll_voter_get_or_create",
    "poll_voter_get",
    "poll_voter_is_voter",
    "poll_voters_for_poll",
    "poll_voters_with_users",
    "poll_voter_mark_voted",
    "poll_voters_batch_insert",
    "poll_has_voted",
]
