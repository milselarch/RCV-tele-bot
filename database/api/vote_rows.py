"""
Vote rankings (`voterankings`).

One row per (voter, rank): either `option_id` is set (a ranked choice) or
`special_value` is negative (`-1` abstain, `-2` withhold) — exactly one of the
two, which the bridge validates before writing.

Ordering matters: `vote_rankings_for_poll` returns rows ordered
`(poll_voter_id, ranking)` because the tally (`PyVotesCounter`) expects each
voter's preference list to arrive contiguously.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, TypeAlias

from database import backend


@dataclass
class VoteRankingRow(object):
    """
    Immutable snapshot of a `voterankings` row.
    """

    id: int
    poll_voter_id: int
    option_id: int | None
    special_value: int | None
    ranking: int

    @classmethod
    def from_row(cls, row) -> VoteRankingRow:
        if isinstance(row, cls):
            return row
        return cls(
            id=row.id,
            poll_voter_id=row.poll_voter_id,
            option_id=row.option_id,
            special_value=row.special_value,
            ranking=row.ranking,
        )


#: One ranking as the bridge takes it: `(option_id, special_value, ranking)`,
#: where exactly one of the first two is set.
VoteRankingInput: TypeAlias = tuple[Optional[int], Optional[int], int]


def vote_rankings_for_poll(poll_id: int) -> List[VoteRankingRow]:
    """
    All rankings for a poll, ordered `(poll_voter_id, ranking)`.

    The tally (`PyVotesCounter`) expects each voter's preference list to
    arrive contiguously, so the ordering is part of the contract.
    """
    return [
        VoteRankingRow.from_row(row)
        for row in backend.rust().vote_rankings_for_poll(poll_id=poll_id)
    ]


def vote_rankings_clear(poll_voter_id: int) -> int:
    """
    Delete all rankings for a voter; returns the number of rows removed.
    """
    return backend.rust().vote_rankings_clear(poll_voter_id=poll_voter_id)


def vote_rankings_replace(
    poll_voter_id: int, rows: Sequence[VoteRankingInput]
) -> int:
    """
    Clear then insert one voter's rankings, atomically.
    """
    return backend.rust().vote_rankings_replace(
        poll_voter_id=poll_voter_id, rows=rows
    )


def vote_cast(
    poll_id: int, poll_voter_id: int, rows: Sequence[VoteRankingInput]
) -> bool:
    """
    The whole vote-cast transaction; returns `is_first_vote`.

    Replaces the voter's rankings and, on a first-time vote, marks the voter
    as having voted and bumps the poll's vote counter — all inside one
    transaction, so a crash cannot leave a half-recorded vote or a double
    counted first vote.
    """
    rows = [(a, b, int(c)) for a, b, c in rows]
    return backend.rust().cast_vote(
        poll_id=poll_id, poll_voter_id=poll_voter_id, rows=rows
    )


__all__ = [
    "VoteRankingRow",
    "vote_rankings_for_poll",
    "vote_rankings_clear",
    "vote_rankings_replace",
    "vote_cast",
]
