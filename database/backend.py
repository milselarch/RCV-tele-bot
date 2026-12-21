"""Python <-> database boundary.

`RCV_DB_BACKEND` selects which layer actually talks to MariaDB:

* ``peewee`` (default for now) - the existing peewee models.
* ``rust`` - the `rcv_db_py` extension module (diesel based).

Both backends are exercised by the same test-suite
(``tests/test_db_backend_parity.py``), so a call site can be ported
independently of the others. See ``docs/rcv_db_port_plan.md``.
"""

from __future__ import annotations

import asyncio
import datetime
import functools
import os

PEWEE = "peewee"
RUST = "rust"

BACKEND = (os.environ.get("RCV_DB_BACKEND") or PEWEE).strip().lower()

if BACKEND not in (PEWEE, RUST):
    raise RuntimeError(
        f"RCV_DB_BACKEND must be {PEWEE!r} or {RUST!r}, got {BACKEND!r}"
    )

DEFAULT_POOL_SIZE = 10

_rust_module = None


def is_rust() -> bool:
    return BACKEND == RUST


def _import():
    global _rust_module
    if _rust_module is None:
        import rcv_db_py

        _rust_module = rcv_db_py
    return _rust_module


def init(url: str | None = None, max_size: int | None = None):
    """Initialise the rust connection pool (process-wide, idempotent)."""
    module = _import()
    if module.is_pool_initialised():
        return module
    url = url or os.environ.get("RCV_DB_URL") or os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "RCV_DB_BACKEND=rust requires RCV_DB_URL (or DATABASE_URL) to be "
            "set"
        )
    size = max_size or int(
        os.environ.get("RCV_DB_POOL_SIZE") or DEFAULT_POOL_SIZE
    )
    module.init_pool(url, max_size=size)
    return module


def rust():
    """The rust bridge, which must already have an initialised pool."""
    module = _import()
    if not module.is_pool_initialised():
        raise RuntimeError(
            "rcv_db_py pool is not initialised; call database.backend.init() "
            "at startup (or set RCV_DB_URL)"
        )
    return module


def now() -> datetime.datetime:
    """`datetime.datetime.now()` - or its rust equivalent (UTC)."""
    if is_rust():
        return rust().now()
    return datetime.datetime.now()


async def aio(fn, /, *args, **kwargs):
    """Run a blocking database call without stalling the event loop."""
    return await asyncio.to_thread(functools.partial(fn, *args, **kwargs))
