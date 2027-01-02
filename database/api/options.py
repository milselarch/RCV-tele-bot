"""
Poll options (`polloptions`).

Options are ordered by `option_number` everywhere: the display order, the
`/vote` number mapping and the tally all depend on it, so every function that
returns more than one row sorts the same way.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence

from database import backend
from database.errors import DoesNotExist


@dataclass
class PollOptionRow(object):
    """
    Immutable snapshot of a `polloptions` row.
    """

    id: int
    poll_id: int
    option_name: str
    option_number: int

    @classmethod
    def from_row(cls, row) -> PollOptionRow:
        if isinstance(row, cls):
            return row
        return cls(
            id=row.id,
            poll_id=row.poll_id,
            option_name=row.option_name,
            option_number=row.option_number,
        )


def poll_options_for_poll(poll_id: int) -> List[PollOptionRow]:
    """
    Every option of the poll, ordered by `option_number`.

    Ordered by `option_number`, not by insertion order.
    """
    return [
        PollOptionRow.from_row(row)
        for row in backend.rust().poll_options_for_poll(poll_id=poll_id)
    ]


def poll_option_get(option_id: int) -> PollOptionRow:
    """
    Fetch one option; raises `DoesNotExist`.
    """
    rust = backend.rust()
    try:
        return PollOptionRow.from_row(
            rust.poll_option_get(option_id=option_id)
        )
    except backend.NotFound as e:
        raise DoesNotExist(option_id) from e


def poll_option_get_or_none(option_id: int) -> Optional[PollOptionRow]:
    try:
        return poll_option_get(option_id)
    except DoesNotExist:
        return None


def poll_options_batch_insert(poll_id: int, rows: Sequence[Sequence]) -> int:
    """
    Insert a poll's options in one statement.

    `rows` is a sequence of `(option_name, option_number)`; duplicate keys or
    bad values surface as `DatabaseError` from the `(id, ...)` constraints.
    """
    rows = [(str(name), int(number)) for name, number in rows]
    if not rows:
        return 0
    return backend.rust().poll_options_batch_insert(poll_id=poll_id, rows=rows)


def poll_option_create(
    poll_id: int, option_name: str, option_number: int
) -> PollOptionRow:
    """
    Insert a single option and return the stored row.

    Goes through the batch-insert path (a batch of one): the bot always
    inserts a poll's options as a set, so `rcv_db` has no separate single-row
    variant.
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
        raise DoesNotExist(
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
