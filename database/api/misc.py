"""
Timestamps and the periodic pruning entry points.
"""

from __future__ import annotations

from database import backend


def now():
    """
    The crate clock (UTC, whole seconds) — the only "current time" source.
    """
    return backend.now()


def prune_expired_payments() -> None:
    """
    Drop unpaid receipts that expired without being paid.
    """
    from database.api import payments

    payments.payment_prune_expired()


def prune_expired_contexts() -> None:
    """
    Drop conversation state older than the backlog window.
    """
    from database.api import contexts

    contexts.prune_expired_callback_contexts()
    contexts.prune_expired_message_contexts()
