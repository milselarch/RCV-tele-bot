"""
Poll winners: the tally cache.

The three states this table can be in are load-bearing (`helpers/rcv_tally.py`
uses the read error as its "recompute me" signal):

===========================================  ==============================
database state                               `poll_winner_read_id`
===========================================  ==============================
no `pollwinners` row                         `Err(DoesNotExist)`
row with `option_id IS NULL`                 `Ok(None)` (tie / no winner)
row with `option_id = n`                     `Ok(n)`
===========================================  ==============================

A stored tie must never look like "not computed yet", otherwise every read
would re-run the tally.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from result import Err, Ok, Result

from database import backend
from database.errors import DoesNotExist


@dataclass
class PollWinnerRow(object):
    """
    Immutable snapshot of a `pollwinners` row (`option_id=None` = tie).
    """

    id: int
    poll_id: int
    option_id: Optional[int]

    @classmethod
    def from_row(cls, row) -> PollWinnerRow:
        if isinstance(row, cls):
            return row
        return cls(id=row.id, poll_id=row.poll_id, option_id=row.option_id)


def poll_winner_read_id(
    poll_id: int,
) -> Result[Optional[int], DoesNotExist]:
    """
    Read the cached winner.

    `Err(DoesNotExist)` means "no cached tally", `Ok(None)` a stored tie.
    """
    rust = backend.rust()
    try:
        return Ok(rust.poll_winner_read_id(poll_id=poll_id))
    except backend.NotFound:
        return Err(DoesNotExist(poll_id))


def poll_winner_get_or_create(
    poll_id: int, option_id: Optional[int]
) -> PollWinnerRow:
    """
    Cache the tally result, keeping at most one row per poll.

    The bridge keys on `poll_id` alone and overwrites an existing row, so
    re-running the tally is idempotent (see the divergence list in
    `rcv_db/README.md`).
    """
    return PollWinnerRow.from_row(
        backend.rust().poll_winner_save(poll_id=poll_id, option_id=option_id)
    )


def poll_winner_delete(poll_id: int) -> int:
    """
    Drop the cached winner (e.g. when a poll is reopened).
    """
    return backend.rust().poll_winner_delete(poll_id=poll_id)


__all__ = [
    "PollWinnerRow",
    "poll_winner_read_id",
    "poll_winner_get_or_create",
    "poll_winner_delete",
]
