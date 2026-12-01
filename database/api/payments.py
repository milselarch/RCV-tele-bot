"""Payments + support tickets.

Ports of the peewee call sites in ``handlers/payment_handlers.py``,
``handlers/start_handlers.py`` and ``bot.py``.
"""

from __future__ import annotations

from database import backend, db
from database.database import Payments, SupportTickets


def payment_create(
    user_id: int,
    amount: int,
    telegram_payment_charge_id: str = "",
    invoice_payload: str = "",
):
    """`Payments.build_from_fields(...).create()`."""
    if backend.is_rust():
        return backend.rust().payment_create(
            user_id, amount, telegram_payment_charge_id, invoice_payload
        )
    return Payments.build_from_fields(
        user_id=user_id,
        amount=amount,
        telegram_payment_charge_id=telegram_payment_charge_id,
        invoice_payload=invoice_payload,
    ).create()


def payment_get(payment_id: int):
    """`Payments.build_from_fields(payment_id=...).safe_get()`; None if absent."""
    if backend.is_rust():
        raise_id = payment_id
        try:
            return backend.rust().payment_get(raise_id)
        except backend.rust().NotFound:
            return None
    res = Payments.build_from_fields(payment_id=payment_id).safe_get()
    return None if res.is_err() else res.unwrap()


def payment_get_by_charge_id(telegram_payment_charge_id: str):
    """`Payments.build_from_fields(telegram_payment_charge_id=...).safe_get()`."""
    if backend.is_rust():
        try:
            return backend.rust().payment_get_by_charge_id(
                telegram_payment_charge_id
            )
        except backend.rust().NotFound:
            return None
    res = Payments.build_from_fields(
        telegram_payment_charge_id=telegram_payment_charge_id
    ).safe_get()
    return None if res.is_err() else res.unwrap()


def payment_update(payment_id: int, **kwargs):
    """`receipt.field = value; receipt.save()` -> one atomic UPDATE."""
    if backend.is_rust():
        return backend.rust().payment_update(payment_id, **kwargs)
    allowed = {
        "telegram_payment_charge_id", "amount", "paid", "processed",
        "invoice_payload", "refunded_at", "refund_amount",
    }
    unknown = set(kwargs) - allowed
    if unknown:
        raise TypeError(f"unsupported payment fields: {sorted(unknown)}")
    receipt = payment_get(payment_id)
    if receipt is None:
        raise Payments.DoesNotExist(payment_id)
    for field, value in kwargs.items():
        setattr(receipt, field, value)
    receipt.save()
    return receipt


def payment_apply_voter_increase(
    poll_id: int, payment_id: int, voters_increase: int
) -> tuple:
    """`_process_payment` — raise the poll's voter limit and mark the receipt
    processed, in one transaction.

    Returns `(initial_max_voters, new_max_voters, receipt)`.
    """
    if backend.is_rust():
        initial, new_max, receipt = (
            backend.rust().payment_apply_voter_increase(
                poll_id, payment_id, voters_increase
            )
        )
        return initial, new_max, receipt

    from database.api import polls as _polls

    with db.atomic():
        initial_max_voters = _polls.poll_get(poll_id).max_voters
        new_max_voters = initial_max_voters + voters_increase
        _polls.poll_update(poll_id, max_voters=new_max_voters)
        receipt = payment_update(payment_id, processed=True)

    return initial_max_voters, new_max_voters, receipt


def payment_list_by_user(user_id: int):
    if backend.is_rust():
        return backend.rust().payment_list_by_user(user_id)
    return list(
        Payments.select().where(Payments.user_id == user_id).order_by(
            Payments.id
        )
    )


def payment_prune_expired() -> None:
    """`Payments.prune_expired()` — unpaid receipts older than 48h."""
    if backend.is_rust():
        return backend.rust().payment_prune_expired()
    return Payments.prune_expired()


def support_ticket_create(
    info: str, is_payment_support: bool = False, resolved: bool = False
):
    """`SupportTickets.build_from_fields(...).create()`."""
    if backend.is_rust():
        return backend.rust().support_ticket_create(
            info, is_payment_support, resolved
        )
    return SupportTickets.build_from_fields(
        info=info, is_payment_support=is_payment_support, resolved=resolved
    ).create()


def support_ticket_get(ticket_id: int):
    """`SupportTickets.build_from_fields(ticket_id=...).safe_get()`."""
    if backend.is_rust():
        try:
            return backend.rust().support_ticket_get(ticket_id)
        except backend.rust().NotFound:
            return None
    res = SupportTickets.build_from_fields(ticket_id=ticket_id).safe_get()
    return None if res.is_err() else res.unwrap()


def support_ticket_list(resolved: bool | None = None):
    if backend.is_rust():
        return backend.rust().support_ticket_list(resolved)
    query = SupportTickets.select()
    if resolved is not None:
        query = query.where(SupportTickets.resolved == resolved)
    return list(query.order_by(SupportTickets.id))
