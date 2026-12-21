"""Timestamps and the periodic pruning entry points."""

from __future__ import annotations

from database import backend
from database.database import (
    CallbackContextState, MessageContextState, Payments,
)


def now():
    """`datetime.datetime.now()` (rust backend: UTC)."""
    return backend.now()


def prune_expired_payments() -> None:
    if backend.is_rust():
        return backend.rust().payment_prune_expired()
    return Payments.prune_expired()


def prune_expired_contexts() -> None:
    from database.api import contexts
    contexts.prune_expired_callback_contexts()
    contexts.prune_expired_message_contexts()
