"""
Poll voters / registrations (`pollvoters`).

These are the rows that decide who may vote: `(poll_id, user_id)` is unique,
and a row survives a closed poll even after the account behind it is deleted
(`user_id` becomes `NULL` instead — see `database/api/users.py`).

`poll_voter_get` returns a `Result` rather than raising: the `Err` carries the
`DoesNotExist` signal that call sites branch on ("not registered yet, maybe
auto-enrol from the username whitelist"), which is different from an
unexpected database failure (those raise).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from result import Err, Ok, Result

from database import backend
from database.api.users import UserRow
from database.errors import DoesNotExist


@dataclass
class PollVoterRow(object):
    """
    Immutable snapshot of a `pollvoters` row.
    """

    id: int
    poll_id: int
    user_id: Optional[int]
    voted: bool

    @classmethod
    def from_row(cls, row) -> PollVoterRow:
        if isinstance(row, cls):
            return row
        return cls(
            id=row.id,
            poll_id=row.poll_id,
            user_id=row.user_id,
            voted=row.voted,
        )


class VoterLimitReached(Exception):
    """
    A new registration would push the poll past `max_voters`.

    Not a database error: the caller reports it to the user. The registration
    is undone before this is raised, so the `pollvoters` table never keeps a
    refused row.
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
    """
    Register a voter, honouring the poll's voter limit.

    The whole `PollService.register_user_id` sequence as one transaction:
    read the poll, get-or-create the registration, refuse (and undo) a *new*
    registration when the poll is already at `max_voters`, and bump
    `polls.num_voters` for a new registration unless it came from the
    username whitelist (which counted the voter when whitelisting).

    Returns `(row, created)`; raises `DoesNotExist` for a missing poll and
    `VoterLimitReached` for a refused registration.
    """
    rust = backend.rust()
    try:
        row, created = rust.poll_voter_register(
            poll_id=poll_id,
            user_id=user_id,
            ignore_voter_limit=ignore_voter_limit,
            from_whitelist=from_whitelist,
        )
    except backend.NotFound as e:
        raise DoesNotExist(poll_id) from e
    except backend.VoterLimitReached as e:
        raise VoterLimitReached(poll_id) from e
    return PollVoterRow.from_row(row), created


def poll_voter_get_or_create(
    poll_id: int, user_id: int
) -> Tuple[PollVoterRow, bool]:
    """
    Register a voter if needed -> `(row, created)`.

    The bridge uses `ON DUPLICATE KEY UPDATE` on the unique key and reports
    `created` from a pre-insert existence check, so under a genuine race both
    racing callers can see `created=True`. The flag is informational; the row
    they get back is the same one.
    """
    row, created = backend.rust().poll_voter_get_or_create(
        poll_id=poll_id, user_id=user_id
    )
    return PollVoterRow.from_row(row), created


def poll_voter_get(
    poll_id: int, user_id: int
) -> Result[PollVoterRow, DoesNotExist]:
    """
    Read one registration.

    `Err(DoesNotExist)` means "not registered for this poll".
    """
    row = backend.rust().poll_voter_get(
        poll_id=poll_id, user_id=user_id
    )
    if row is None:
        return Err(DoesNotExist(poll_id))
    return Ok(PollVoterRow.from_row(row))


def poll_voter_is_voter(poll_id: int, user_id: int) -> bool:
    """
    Whether the user is registered to vote for the poll.
    """
    rust = backend.rust()
    return rust.poll_voter_get(poll_id=poll_id, user_id=user_id) is not None


def poll_voters_for_poll(poll_id: int) -> List[PollVoterRow]:
    """
    All registrations for a poll, ordered by row id.
    """
    return [
        PollVoterRow.from_row(row)
        for row in backend.rust().poll_voters_for_poll(poll_id=poll_id)
    ]


def poll_voters_with_users(
    poll_id: int,
) -> List[Tuple[PollVoterRow, Optional[UserRow]]]:
    """
    `bot.py`'s voter list: registrations joined to their accounts.

    The user is `None` when the account was deleted while the poll was closed
    (`pollvoters.user_id` nulled out instead of the row being dropped).
    """
    return [
        (
            PollVoterRow.from_row(row.voter),
            None if row.user is None else UserRow.from_row(row.user),
        )
        for row in backend.rust().poll_voters_with_users(poll_id=poll_id)
    ]


def poll_voter_mark_voted(poll_voter_id: int) -> None:
    """
    Mark a registration as having cast a vote.
    """
    return backend.rust().poll_voter_mark_voted(poll_voter_id=poll_voter_id)


def poll_voters_batch_insert(poll_id: int, user_ids: Sequence[int]) -> int:
    """
    Pre-register several users for a poll.

    Duplicate `(poll_id, user_id)` pairs raise (only the `users` batch insert
    ignores conflicts).
    """
    user_ids = [int(user_id) for user_id in user_ids]
    if not user_ids:
        return 0
    return backend.rust().poll_voters_batch_insert(
        poll_id=poll_id, user_ids=user_ids
    )


def poll_has_voted(poll_id: int, user_id: int) -> bool:
    """
    True if this registration has already cast a vote.

    Unregistered users count as "has not voted" (there is no row to mark).
    """
    return backend.rust().has_voted(poll_id=poll_id, user_id=user_id)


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
