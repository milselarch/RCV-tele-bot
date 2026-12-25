"""
Python <-> database boundary.

The bot has exactly **one** database layer: `rcv_db_py`, the pyo3 extension
around the diesel-based `rcv_db` crate. Python never issues SQL itself; every
query goes through a named function in `database/api/*`, which in turn calls
this bridge.

The connection pool is process-wide and created once by `init()` (usually via
`database.schema.initialize_db` at startup):

* `init(url, max_size)` - build the `r2d2` pool; idempotent.
* `rust()` - the extension module, for `database/api/*` only.
* `now()` - the crate clock (UTC), so cutoffs compare against stored values.
* `aio(fn, ...)` - run a blocking query without stalling the asyncio loop.
* `execute_batch(sql)` - schema bootstrap / test fixtures only.

See ``docs/rcv_db_port_plan.md``.
"""

from __future__ import annotations

import asyncio
import datetime
import functools
import os

DEFAULT_POOL_SIZE = 10

_rust_module = None


def _import():
    global _rust_module
    if _rust_module is None:
        import rcv_db_py

        _rust_module = rcv_db_py
    return _rust_module


def init(url: str | None = None, max_size: int | None = None):
    """
    Initialise the rust connection pool (process-wide, idempotent).
    """
    module = _import()
    if module.is_pool_initialised():
        return module
    url = url or os.environ.get("RCV_DB_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "the database URL is not configured: set database.* in the config "
            "file (or RCV_DB_URL / DATABASE_URL)"
        )
    size = max_size or int(
        os.environ.get("RCV_DB_POOL_SIZE") or DEFAULT_POOL_SIZE
    )
    module.init_pool(url, max_size=size)
    return module


def rust():
    """
    The rust bridge, which must already have an initialised pool.
    """
    module = _import()
    if not module.is_pool_initialised():
        raise RuntimeError(
            "rcv_db_py pool is not initialised; call database.initialize_db() "
            "at startup"
        )
    return module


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
