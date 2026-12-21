"""Poll winners (`database/database.py::PollWinners`).

Phase 4 of the rcv_db port. This table is the tally cache, and the three states
it can be in are load-bearing (`helpers/rcv_tally.py` uses the read error as
its "recompute me" signal):

===========================================  ==============================
database state                               `poll_winner_read_id`
===========================================  ==============================
no `pollwinners` row                         `Err(PollWinners.DoesNotExist)`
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

from database import backend, db
from database.database import PollWinners


@dataclass
class PollWinnerRow:
    """Immutable snapshot of a `pollwinners` row (`option_id=None` = tie)."""

    id: int
    poll_id: int
    option_id: Optional[int]

    @classmethod
    def from_row(cls, row) -> "PollWinnerRow":
        if isinstance(row, cls):
            return row
        return cls(id=row.id, poll_id=row.poll_id, option_id=row.option_id)


def poll_winner_read_id(
    poll_id: int,
) -> Result[Optional[int], "PollWinners.DoesNotExist"]:
    """`PollWinners.read_poll_winner_id`, with the tie case fixed.

    The pre-port helper inspected `poll_winner.option.id`, which raises
    `AttributeError` for a stored tie (`option` is `None`). A tie now reads
    back as `Ok(None)`, which is what every caller already assumed.
    """
    if backend.is_rust():
        rust = backend.rust()
        try:
            return Ok(rust.poll_winner_read_id(poll_id))
        except rust.NotFound:
            return Err(PollWinners.DoesNotExist(poll_id))
    res = PollWinners.build_from_fields(poll_id=poll_id).safe_get()
    if res.is_err():
        return Err(res.unwrap_err())
    return Ok(res.unwrap().option_id)


def poll_winner_get_or_create(
    poll_id: int, option_id: Optional[int]
) -> PollWinnerRow:
    """Cache the tally result.

    Two deliberate differences, both documented in the port plan:

    * the rust bridge keys on `poll_id` alone and **overwrites** an existing
      row, while peewee's `get_or_create` matches on `(poll_id, option_id)` and
      would insert a *second* row for a poll whose cached winner differs, and
      `poll_winner_read_id` then fails with `MultipleObjectsReturned`. The
      peewee branch below therefore reuses the existing row instead, so both
      backends keep at most one winner row per poll;
    * `option_id=None` (a tie) is stored as SQL `NULL`, not skipped.
    """
    if backend.is_rust():
        return PollWinnerRow.from_row(
            backend.rust().poll_winner_save(poll_id, option_id)
        )
    with db.atomic():
        existing = PollWinners.get_or_none(PollWinners.poll == poll_id)
        if existing is not None:
            if existing.option_id != option_id:
                PollWinners.update(option_id=option_id).where(
                    PollWinners.id == existing.id
                ).execute()
            return PollWinnerRow(
                id=existing.id, poll_id=poll_id, option_id=option_id
            )
        winner_id = PollWinners.insert(
            poll=poll_id, option=option_id
        ).execute()
    return PollWinnerRow(id=winner_id, poll_id=poll_id, option_id=option_id)


def poll_winner_delete(poll_id: int) -> int:
    """Drop the cached winner (e.g. when a poll is reopened)."""
    if backend.is_rust():
        return backend.rust().poll_winner_delete(poll_id)
    return PollWinners.delete().where(PollWinners.poll == poll_id).execute()


__all__ = [
    "PollWinnerRow",
    "poll_winner_read_id",
    "poll_winner_get_or_create",
    "poll_winner_delete",
]
