"""Vote rankings (`database/database.py::VoteRankings`).

Phase 4 of the rcv_db port. One row per (voter, rank): either `option_id` is
set (a ranked choice) or `special_value` is negative (`-1` abstain, `-2`
withhold) — exactly one of the two, which the rust side validates client-side
before writing.

Ordering matters: `vote_rankings_for_poll` returns rows ordered
`(poll_voter_id, ranking)` because the tally (`PyVotesCounter`) expects each
voter's preference list to arrive contiguously.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence

from database import backend, db
from database.database import PollVoters, Polls, VoteRankings


@dataclass
class VoteRankingRow:
    """Immutable snapshot of a `voterankings` row (peewee or rust)."""

    id: int
    poll_voter_id: int
    option_id: int | None
    special_value: int | None
    ranking: int

    @classmethod
    def from_row(cls, row) -> "VoteRankingRow":
        if isinstance(row, cls):
            return row
        return cls(
            id=row.id,
            poll_voter_id=row.poll_voter_id,
            option_id=row.option_id,
            special_value=row.special_value,
            ranking=row.ranking,
        )


def _as_dicts(rows: Sequence[Sequence]) -> List[dict]:
    """`(option_id, special_value, ranking)` -> insertable dicts.

    Validates the exactly-one-of invariant here as well as in rust, so a bad
    ranking set fails the same way on both backends instead of only being
    rejected by the client-side `CHECK (special_value < 0)` (which permits
    `option_id IS NULL AND special_value IS NULL`).
    """
    out = []
    for option_id, special_value, ranking in rows:
        has_option = option_id is not None
        has_special = special_value is not None and special_value < 0
        if has_option == has_special:
            raise ValueError(
                "vote ranking must set exactly one of option_id / "
                f"special_value(<0), got {option_id!r} / {special_value!r}"
            )
        out.append(
            {
                "option": option_id,
                "special_value": special_value,
                "ranking": int(ranking),
            }
        )
    return out


def vote_rankings_for_poll(poll_id: int) -> List[VoteRankingRow]:
    """All rankings for a poll, ordered `(poll_voter_id, ranking)`.

    The `poll_voters` join is what scopes the rows to one poll; the tally
    depends on the ordering, not on the id order.
    """
    if backend.is_rust():
        return [
            VoteRankingRow.from_row(row)
            for row in backend.rust().vote_rankings_for_poll(poll_id)
        ]
    rows = (
        VoteRankings.select()
        .join(PollVoters, on=(PollVoters.id == VoteRankings.poll_voter))
        .where(PollVoters.poll == poll_id)
        .order_by(PollVoters.id, VoteRankings.ranking)
    )
    return [VoteRankingRow.from_row(row) for row in rows]


def vote_rankings_clear(poll_voter_id: int) -> int:
    """Delete all rankings for a voter; returns the number of rows removed."""
    if backend.is_rust():
        return backend.rust().vote_rankings_clear(poll_voter_id)
    return (
        VoteRankings.delete()
        .where(VoteRankings.poll_voter == poll_voter_id)
        .execute()
    )


def vote_rankings_replace(
    poll_voter_id: int, rows: Sequence[Sequence]
) -> int:
    """Clear then insert one voter's rankings, atomically."""
    rows = [tuple(row) for row in rows]
    if backend.is_rust():
        return backend.rust().vote_rankings_replace(poll_voter_id, rows)
    entries = _as_dicts(rows)
    for entry in entries:
        entry["poll_voter"] = poll_voter_id
    with db.atomic():
        deleted = (
            VoteRankings.delete()
            .where(VoteRankings.poll_voter == poll_voter_id)
            .execute()
        )
        inserted = (
            VoteRankings.insert_many(entries).execute() if entries else 0
        )
    return deleted + inserted


def vote_cast(
    poll_id: int, poll_voter_id: int, rows: Sequence[Sequence]
) -> bool:
    """The whole vote-cast transaction; returns `is_first_vote`.

    Replaces the voter's rankings and, on a first-time vote, marks the voter
    as having voted and bumps the poll's vote counter — all inside one
    transaction, so a crash cannot leave a half-recorded vote or a double
    counted first vote.
    """
    rows = [tuple(row) for row in rows]
    if backend.is_rust():
        return backend.rust().cast_vote(poll_id, poll_voter_id, rows)
    entries = _as_dicts(rows)
    for entry in entries:
        entry["poll_voter"] = poll_voter_id
    with db.atomic():
        deleted = (
            VoteRankings.delete()
            .where(VoteRankings.poll_voter == poll_voter_id)
            .execute()
        )
        is_first_vote = deleted == 0
        if entries:
            VoteRankings.insert_many(entries).execute()
        if is_first_vote:
            PollVoters.update(voted=True).where(
                PollVoters.id == poll_voter_id
            ).execute()
            Polls.update(num_votes=Polls.num_votes + 1).where(
                Polls.id == poll_id
            ).execute()
    return is_first_vote


__all__ = [
    "VoteRankingRow",
    "vote_rankings_for_poll",
    "vote_rankings_clear",
    "vote_rankings_replace",
    "vote_cast",
]
