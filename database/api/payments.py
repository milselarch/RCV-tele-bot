"""
Payments + support tickets (`payments`, `supporttickets`).

Covers the invoice lifecycle (`handlers/payment_handlers.py`,
`handlers/start_handlers.py`, the admin refund in `bot.py`) and the support
tickets both the `/support` command and the payment flow create.
"""

from __future__ import annotations

from database import backend


def payment_create(
    user_id: int,
    amount: int,
    telegram_payment_charge_id: str = "",
    invoice_payload: str = "",
):
    """
    Create an unpaid receipt for an invoice.
    """
    return backend.rust().payment_create(
        user_id, amount, telegram_payment_charge_id, invoice_payload
    )


def payment_get(payment_id: int):
    """
    Fetch one receipt; None when it does not exist.
    """
    rust = backend.rust()
    try:
        return rust.payment_get(payment_id)
    except backend.NotFound:
        return None


def payment_get_by_charge_id(telegram_payment_charge_id: str):
    """
    Fetch the receipt for a telegram charge id; None when unknown.
    """
    rust = backend.rust()
    try:
        return rust.payment_get_by_charge_id(telegram_payment_charge_id)
    except backend.NotFound:
        return None


def payment_update(payment_id: int, **kwargs):
    """
    Partial update: only the supplied columns are written.

    `refunded_at` follows the double-`None` convention: omitted = leave alone,
    `None` = clear the column, a datetime = set it.
    """
    return backend.rust().payment_update(payment_id, **kwargs)


def payment_apply_voter_increase(
    poll_id: int, payment_id: int, voters_increase: int
) -> tuple:
    """
    `_process_payment` — raise the poll's voter limit and mark the receipt
    processed, in one transaction.

    Neither write can land without the other, so a crash can never sell voters
    that were not recorded (or take payment for nothing).

    Returns `(initial_max_voters, new_max_voters, receipt)`.
    """
    return backend.rust().payment_apply_voter_increase(
        poll_id, payment_id, voters_increase
    )


def payment_list_by_user(user_id: int):
    """
    Every receipt belonging to the user, oldest first.
    """
    return backend.rust().payment_list_by_user(user_id)


def payment_prune_expired() -> None:
    """
    Delete unpaid receipts older than 48h.
    """
    return backend.rust().payment_prune_expired()


def support_ticket_create(
    info: str, is_payment_support: bool = False, resolved: bool = False
):
    """
    Open a support ticket.
    """
    return backend.rust().support_ticket_create(
        info, is_payment_support, resolved
    )


def support_ticket_get(ticket_id: int):
    """
    Fetch one ticket; None when it does not exist.
    """
    rust = backend.rust()
    try:
        return rust.support_ticket_get(ticket_id)
    except backend.NotFound:
        return None


def support_ticket_list(resolved: bool | None = None):
    """
    Every ticket (optionally filtered by resolved state), oldest first.
    """
    return backend.rust().support_ticket_list(resolved)
