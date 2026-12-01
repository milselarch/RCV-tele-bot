"""Poll options (`database/database.py::PollOptions`).

Phase 4 of the rcv_db port. Options are ordered by `option_number` everywhere:
the display order, the `/vote` number mapping and the tally all depend on it,
so every function that returns more than one row sorts the same way on both
backends.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from database import backend
from database.database import PollOptions


@dataclass
class PollOptionRow:
    """Immutable snapshot of a `polloptions` row (peewee or rust)."""

    id: int
    poll_id: int
    option_name: str
    option_number: int

    @classmethod
    def from_row(cls, row) -> "PollOptionRow":
        if isinstance(row, cls):
            return row
        return cls(
            id=row.id,
            poll_id=row.poll_id,
            option_name=row.option_name,
            option_number=row.option_number,
        )


def poll_options_for_poll(poll_id: int) -> List[PollOptionRow]:
    """`PollOptions.select().where(poll == poll_id).order_by(option_number)`.

    Ordered by `option_number`, not by insertion order.
    """
    if backend.is_rust():
        return [
            PollOptionRow.from_row(row)
            for row in backend.rust().poll_options_for_poll(poll_id)
        ]
    return [
        PollOptionRow.from_row(row)
        for row in PollOptions.select()
        .where(PollOptions.poll == poll_id)
        .order_by(PollOptions.option_number)
    ]


def poll_option_get(option_id: int) -> PollOptionRow:
    """Fetch one option; raises `PollOptions.DoesNotExist`."""
    if backend.is_rust():
        rust = backend.rust()
        try:
            return PollOptionRow.from_row(rust.poll_option_get(option_id))
        except rust.NotFound as e:
            raise PollOptions.DoesNotExist(option_id) from e
    row = PollOptions.get_or_none(PollOptions.id == option_id)
    if row is None:
        raise PollOptions.DoesNotExist(option_id)
    return PollOptionRow.from_row(row)


def poll_option_get_or_none(option_id: int) -> Optional[PollOptionRow]:
    try:
        return poll_option_get(option_id)
    except PollOptions.DoesNotExist:
        return None


def poll_options_batch_insert(poll_id: int, rows: Sequence[Sequence]) -> int:
    """`PollOptions.batch_insert([...]).execute()`.

    `rows` is a sequence of `(option_name, option_number)`. Duplicate keys /
    bad values surface as integrity errors on both backends.
    """
    rows = [(str(name), int(number)) for name, number in rows]
    if not rows:
        return 0
    if backend.is_rust():
        return backend.rust().poll_options_batch_insert(poll_id, rows)
    bound = [
        PollOptions.build_from_fields(
            poll_id=poll_id, option_name=name, option_number=number
        )
        for name, number in rows
    ]
    # see voters.poll_voters_batch_insert: peewee returns the first pk here
    PollOptions.batch_insert(bound).execute()
    return len(bound)


def poll_option_create(
    poll_id: int, option_name: str, option_number: int
) -> PollOptionRow:
    """Insert a single option and return the stored row.

    Both branches go through the batch-insert path (a batch of one), which is
    the only insert production uses — `rcv_db` has no single-row variant, so
    this keeps the two backends identical.
    """
    poll_options_batch_insert(poll_id, [(option_name, option_number)])
    rows = [
        row
        for row in poll_options_for_poll(poll_id)
        if (
            row.option_number == option_number
            and row.option_name == option_name
        )
    ]
    if not rows:
        raise PollOptions.DoesNotExist(
            f"option {option_name!r} ({option_number}) for poll {poll_id}"
        )
    return rows[-1]


__all__ = [
    "PollOptionRow",
    "poll_options_for_poll",
    "poll_option_get",
    "poll_option_get_or_none",
    "poll_options_batch_insert",
    "poll_option_create",
]
