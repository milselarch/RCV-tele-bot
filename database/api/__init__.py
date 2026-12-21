"""Backend-neutral data-access functions.

Every call site that used to talk to peewee directly goes through one of
these modules instead; each function dispatches to peewee or to the rust
bridge depending on `database.backend.BACKEND`.

* `payments`   - payments + support tickets (+ the paid voter-limit increase)
* `contexts`   - callback / message conversation state
* `whitelists` - chat + username whitelists (username entries come back as
  `UsernameWhitelistRow` snapshots, not peewee rows)
* `misc`       - timestamps and pruning entry points
* `users`      - account lookups, creation, updates, deletion
* `polls`      - poll rows, ownership checks, counters, status flips
* `options`    - poll options, in display order
* `voters`     - poll registrations (who may vote), with or without accounts
* `vote_rows`  - vote rankings + the atomic vote-cast transaction
* `winners`    - the tally cache (including the tie-vs-not-computed states)

See ``docs/rcv_db_port_plan.md`` for the phase each module belongs to.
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
