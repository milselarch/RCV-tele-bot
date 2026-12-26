"""
Data-access functions: every query the bot runs.

Bot code never issues SQL. Each module below owns one table group and calls
the `rcv_db` bridge (`database.backend.rust()`) with named functions.

* `payments`   - payments + support tickets (+ the paid voter-limit increase)
* `contexts`   - callback / message conversation state
* `whitelists` - chat + username whitelists (`UsernameWhitelistRow` snapshots)
* `misc`       - timestamps and pruning entry points
* `users`      - account lookups, creation, updates, deletion
* `polls`      - poll rows, ownership checks, counters, status flips
* `options`    - poll options, in display order
* `voters`     - poll registrations (who may vote), with or without accounts
* `vote_rows`  - vote rankings + the atomic vote-cast transaction
* `winners`    - the tally cache (including the tie-vs-not-computed states)

See ``docs/rcv_db_port_plan.md`` for the history of this layout.
"""

from . import (  # noqa: F401
    contexts,
    misc,
    options,
    payments,
    polls,
    users,
    vote_rows,
    voters,
    whitelists,
    winners,
)

__all__ = [
    "contexts",
    "misc",
    "options",
    "payments",
    "polls",
    "users",
    "vote_rows",
    "voters",
    "whitelists",
    "winners",
]
