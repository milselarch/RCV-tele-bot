"""
Python <-> database boundary.

The bot has exactly **one** database layer: `rcv_db_py`, the pyo3 extension
around the diesel-based `rcv_db` crate. Python never issues SQL itself; every
query goes through a named function in `database/api/*`, which in turn calls
this bridge.

The connection pool is process-wide and created once by `init()` (usually via
`database.schema.initialize_db` at startup):

* `init(url, max_size)` - build the `r2d2` pool; idempotent.
* `rust()` - the extension's `Db` handle, for `database/api/*` only.
* `NotFound` / `VoterLimitReached` / ... - the bridge's exception classes, so
  call sites write `except backend.NotFound` rather than reaching for the
  module themselves.
* `now()` - the crate clock (UTC), so cutoffs compare against stored values.
* `aio(fn, ...)` - run a blocking query without stalling the asyncio loop.
* `execute_batch(sql)` - schema bootstrap / test fixtures only.

The extension is imported eagerly, and its functions are reached through the
`Db` handle rather than the module: a module object has no nameable type, so
`rust()` would degrade to `Any` and mypy would stop checking ~85 call sites.

See ``docs/rcv_db_port_plan.md``.
"""

from __future__ import annotations

import asyncio
import datetime
import functools
import os
from typing import Optional

# Re-exported for the api layer, which catches them: these have to be real
# objects at runtime, not just a `TYPE_CHECKING` facade.
from rcv_db_py import (
    Clear,
    ConnectionError,
    DatabaseError,
    Db,
    InternalError,
    NotFound,
    # The typed changesets the update functions take; re-exported so the api
    # layer never imports the extension module directly.
    PaymentUpdate,
    PollUpdate,
    PoolError,
    RcvDbError,
    UserUpdate,
    VoterLimitReached,
)

__all__ = [
    "CLEAR",
    "Clear",
    "ConnectionError",
    "DatabaseError",
    "Db",
    "InternalError",
    "NotFound",
    "PaymentUpdate",
    "PollUpdate",
    "PoolError",
    "RcvDbError",
    "UserUpdate",
    "VoterLimitReached",
    "aio",
    "execute_batch",
    "init",
    "now",
    "rust",
]

#: The canonical "set this nullable column to SQL NULL" marker.
#:
#: `None` means "leave the column alone", on every column of every changeset,
#: so clearing one needs something a caller cannot pass by accident. The api
#: modules re-export this instance (`database.api.users.CLEAR`).
CLEAR = Clear()

DEFAULT_POOL_SIZE = 10

_bridge: Optional[Db] = None


def _handle() -> Db:
    """
    The bridge handle: a stateless namespace, created once per process.
    """
    global _bridge
    if _bridge is None:
        _bridge = Db()
    return _bridge


def init(url: str | None = None, max_size: int | None = None) -> Db:
    """
    Initialise the rust connection pool (process-wide, idempotent).
    """
    handle = _handle()
    if handle.is_pool_initialised():
        return handle
    url = url or os.environ.get("RCV_DB_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "the database URL is not configured: set database.* in the config "
            "file (or RCV_DB_URL / DATABASE_URL)"
        )
    size = max_size or int(
        os.environ.get("RCV_DB_POOL_SIZE") or DEFAULT_POOL_SIZE
    )
    handle.init_pool(url, max_size=size)
    return handle


def rust() -> Db:
    """
    The rust bridge, which must already have an initialised pool.

    The functions are methods on the `Db` handle rather than attributes of the
    extension module because a module object has no nameable type: annotating
    this return value is what keeps every `database/api/*` call site checked.
    """
    handle = _handle()
    if not handle.is_pool_initialised():
        raise RuntimeError(
            "rcv_db_py pool is not initialised; call database.initialize_db() "
            "at startup"
        )
    return handle


def now() -> datetime.datetime:
    """
    The crate clock: `Utc::now()` truncated to whole seconds.

    Every timestamp the database holds is UTC, so comparisons against a
    stored value must use this (and never the host clock, which is local).
    """
    return rust().now()


async def aio(fn, /, *args, **kwargs):
    """
    Run a blocking database call without stalling the event loop.
    """
    return await asyncio.to_thread(functools.partial(fn, *args, **kwargs))


def execute_batch(sql: str) -> None:
    """
    Run semicolon-separated SQL verbatim (schema bootstrap, test fixtures).

    Not to be used by bot code: everything else goes through `database.api`.
    """
    rust().execute_batch(sql)
