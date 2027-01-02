"""
Payments + support tickets (`payments`, `supporttickets`).

Covers the invoice lifecycle (`handlers/payment_handlers.py`,
`handlers/start_handlers.py`, the admin refund in `bot.py`) and the support
tickets both the `/support` command and the payment flow create.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from database import backend

#: Set a nullable column to SQL `NULL`
#: (`payment_update(id, refunded_at=CLEAR)`). `None`, or leaving the argument
#: out, means "don't touch this column".
CLEAR = backend.CLEAR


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
        user_id=user_id,
        amount=amount,
        telegram_payment_charge_id=telegram_payment_charge_id,
        invoice_payload=invoice_payload,
    )


def payment_get(payment_id: int):
    """
    Fetch one receipt; None when it does not exist.
    """
    rust = backend.rust()
    try:
        return rust.payment_get(payment_id=payment_id)
    except backend.NotFound:
        return None


def payment_get_by_charge_id(telegram_payment_charge_id: str):
    """
    Fetch the receipt for a telegram charge id; None when unknown.
    """
    rust = backend.rust()
    try:
        return rust.payment_get_by_charge_id(
            charge_id=telegram_payment_charge_id
        )
    except backend.NotFound:
        return None


def payment_update(
    payment_id: int,
    *,
    telegram_payment_charge_id: Optional[str] = None,
    amount: Optional[int] = None,
    paid: Optional[bool] = None,
    processed: Optional[bool] = None,
    invoice_payload: Optional[str] = None,
    refunded_at: Optional[datetime] | backend.Clear = None,
    refund_amount: Optional[int] = None,
):
    """
    Partial update: `None` leaves that column alone.

    `refunded_at` is nullable; pass `CLEAR` to set it to SQL `NULL`. The
    columns are spelled out, and the bridge's `backend.PaymentUpdate` is
    generated with the same names, so a typo is a type error rather than a
    silent no-op.
    """
    return backend.rust().payment_update(
        payment_id=payment_id,
        update=backend.PaymentUpdate(
            telegram_payment_charge_id=telegram_payment_charge_id,
            amount=amount,
            paid=paid,
            processed=processed,
            invoice_payload=invoice_payload,
            refunded_at=refunded_at,
            refund_amount=refund_amount,
        ),
    )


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
        poll_id=poll_id, payment_id=payment_id, voters_increase=voters_increase
    )


def payment_list_by_user(user_id: int):
    """
    Every receipt belonging to the user, oldest first.
    """
    return backend.rust().payment_list_by_user(user_id=user_id)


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
        info=info, is_payment_support=is_payment_support, resolved=resolved
    )


def support_ticket_get(ticket_id: int):
    """
    Fetch one ticket; None when it does not exist.
    """
    rust = backend.rust()
    try:
        return rust.support_ticket_get(ticket_id=ticket_id)
    except backend.NotFound:
        return None


def support_ticket_list(resolved: bool | None = None):
    """
    Every ticket (optionally filtered by resolved state), oldest first.
    """
    return backend.rust().support_ticket_list(resolved=resolved)
