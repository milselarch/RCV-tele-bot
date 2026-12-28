"""
Database layer tests: the api modules against a real MariaDB.

    RCV_DB_TEST_URL=mysql://rcv:rcv@127.0.0.1:3307/rcv_test \
        python -m pytest tests/test_database.py -q

This is the suite that covers `database/api/*` and `database/schema.py`: every
assertion goes through the same `rcv_db_py` bridge the bot uses, against the
production DDL in `database/schema.sql` (never a DDL the tests invented), so
column names, nullability and indexes are exercised exactly as deployed.

Fixtures that the api layer deliberately does not expose (a registration whose
account was deleted, backdated timestamps) are written with
`backend.execute_batch`, the documented escape hatch for test setup.

The suite fails (rather than skips) when `RCV_DB_TEST_URL` is unset, and it
refuses to run against a database whose name does not contain "test".
"""

from __future__ import annotations

import datetime
from urllib.parse import urlparse

import pytest

from database import backend, schema
from database.api import (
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
from database.chat_context import (
    ChatContextStateTypes, MessageContextStateTypes
)
from database.errors import DoesNotExist
from process_env import first_env


def _test_url() -> str:
    url = first_env("RCV_DB_TEST_URL", "DATABASE_URL")
    assert url, (
        "RCV_DB_TEST_URL must be set to run the database tests "
        "(see scripts/devdb.sh)"
    )
    return url


def _db_name(url: str) -> str:
    return urlparse(url).path.lstrip("/")


@pytest.fixture(scope="session", autouse=True)
def test_database():
    url = _test_url()
    name = _db_name(url)
    assert "test" in name.lower(), (
        f"refusing to run destructive tests against database {name!r}"
    )
    backend.init(url=url, max_size=4)
    backend.execute_batch(sql=schema.schema_sql())
    return name


@pytest.fixture(autouse=True)
def clean_tables(test_database):
    """
    Truncate every table before each test.
    """
    schema.truncate_all()
    yield
    schema.truncate_all()


def _exec(sql: str) -> None:
    """
    Run SQL for a fixture the api layer does not expose.
    """
    backend.execute_batch(sql=sql)


def _make_user(tele_id: int = 9_900_100_001) -> int:
    return users.user_create(tele_id=tele_id).id


def _make_poll(creator_id: int, **kwargs) -> int:
    """
    Insert a poll row with the production column set.

    `close_time` is NOT NULL without a server-side default, so every fixture
    has to supply one.
    """
    closed = kwargs.pop("closed", False)
    open_time = kwargs.pop("open_time", None) or backend.now()
    close_time = kwargs.pop("close_time", None) or (
        backend.now() + datetime.timedelta(days=1)
    )
    poll = polls.poll_create(
        desc=kwargs.pop("desc", "parity poll"),
        creator_id=creator_id,
        close_time=close_time,
        open_time=open_time,
        vote_algorithm=kwargs.pop("vote_algorithm", 0),
        open_registration=kwargs.pop("open_registration", False),
        max_voters=kwargs.pop("max_voters", 20),
        auto_refill=kwargs.pop("auto_refill", False),
        num_voters=kwargs.pop("num_voters", 10),
    )
    assert not kwargs, f"unsupported poll fixture fields: {sorted(kwargs)}"
    if closed:
        polls.poll_set_closed(poll_id=poll.id, closed=True)
    return poll.id


# ---------------------------------------------------------------- payments --

def test_payment_roundtrip():
    user_id = _make_user()

    receipt = payments.payment_create(user_id=user_id, amount=42)
    assert receipt.user_id == user_id
    assert receipt.amount == 42
    assert receipt.paid is False and receipt.processed is False
    assert receipt.telegram_payment_charge_id == ""
    assert receipt.invoice_payload == ""
    assert receipt.refunded_at is None
    assert receipt.refund_amount == 0
    assert isinstance(receipt.created_at, datetime.datetime)

    fetched = payments.payment_get(payment_id=receipt.id)
    assert fetched is not None and fetched.id == receipt.id

    updated = payments.payment_update(
        payment_id=receipt.id, telegram_payment_charge_id="charge-1", paid=True
    )
    assert updated.paid is True
    assert updated.processed is False
    assert updated.telegram_payment_charge_id == "charge-1"

    by_charge = payments.payment_get_by_charge_id(
        telegram_payment_charge_id="charge-1",
    )
    assert by_charge is not None and by_charge.id == receipt.id
    assert payments.payment_get_by_charge_id(
        telegram_payment_charge_id="charge-missing",
    ) is None
    assert payments.payment_get(payment_id=999_999_999) is None

    listed = payments.payment_list_by_user(user_id=user_id)
    assert [p.id for p in listed] == [receipt.id]


def test_payment_prune_expired_drops_only_old_unpaid():
    user_id = _make_user()
    old = payments.payment_create(user_id=user_id, amount=1)
    paid_old = payments.payment_create(user_id=user_id, amount=2)
    fresh = payments.payment_create(user_id=user_id, amount=3)

    stale = backend.now() - datetime.timedelta(days=7)
    _exec(
        "UPDATE payments SET created_at = "
        f"'{stale:%Y-%m-%d %H:%M:%S}' "
        f"WHERE id IN ({old.id}, {paid_old.id})"
    )
    payments.payment_update(payment_id=paid_old.id, paid=True)

    payments.payment_prune_expired()

    remaining = {p.id for p in payments.payment_list_by_user(user_id=user_id)}
    assert remaining == {paid_old.id, fresh.id}


def test_payment_apply_voter_increase_is_all_or_nothing():
    user_id = _make_user()
    poll_id = _make_poll(user_id, max_voters=10)
    receipt = payments.payment_create(user_id=user_id, amount=7)

    initial, new_max, updated = payments.payment_apply_voter_increase(
        poll_id=poll_id, payment_id=receipt.id, voters_increase=6
    )
    assert (initial, new_max) == (10, 16)
    assert updated.processed is True
    assert polls.poll_get(poll_id=poll_id).max_voters == 16

    # a missing poll must leave the receipt untouched
    with pytest.raises(Exception):
        payments.payment_apply_voter_increase(
            poll_id=999_999_999, payment_id=receipt.id, voters_increase=5
        )
    assert payments.payment_get(payment_id=receipt.id).processed is True


def test_payment_update_rejects_unknown_field():
    user_id = _make_user()
    receipt = payments.payment_create(user_id=user_id, amount=5)
    with pytest.raises((TypeError, ValueError)):
        payments.payment_update(payment_id=receipt.id, nope="x")


def test_payment_refunded_at_is_only_cleared_by_the_marker():
    user_id = _make_user()
    receipt = payments.payment_create(user_id=user_id, amount=5)

    stamp = backend.now()
    refunded = payments.payment_update(
        payment_id=receipt.id,
        refunded_at=stamp,
    )
    assert refunded.refunded_at == stamp
    # `None` and an omitted column both leave it alone
    assert payments.payment_update(
        payment_id=receipt.id,
        amount=9,
    ).refunded_at == stamp
    assert payments.payment_update(
        payment_id=receipt.id, refunded_at=None
    ).refunded_at == stamp
    assert payments.payment_update(
        payment_id=receipt.id, amount=9, refunded_at=None
    ).refunded_at == stamp
    cleared = payments.payment_update(
        payment_id=receipt.id,
        refunded_at=payments.CLEAR,
    )
    assert cleared.refunded_at is None
    assert cleared.amount == 9


# ---------------------------------------------------------- support tickets --

def test_support_ticket_roundtrip():
    ticket = payments.support_ticket_create(
        info="help me",
        is_payment_support=True,
    )
    assert ticket.info == "help me"
    assert ticket.is_payment_support is True
    assert ticket.resolved is False

    assert payments.support_ticket_get(ticket_id=ticket.id).id == ticket.id
    assert payments.support_ticket_get(ticket_id=999_999_999) is None

    open_tickets = payments.support_ticket_list(resolved=False)
    assert [t.id for t in open_tickets] == [ticket.id]
    assert payments.support_ticket_list(resolved=True) == []
    assert [t.id for t in payments.support_ticket_list()] == [ticket.id]


# ---------------------------------------------------------------- contexts --

CALLBACK_TYPE = ChatContextStateTypes.POLL_CREATION
CALLBACK_TYPE_2 = ChatContextStateTypes.INCREASE_MAX_VOTERS
MESSAGE_TYPE = MessageContextStateTypes.VOTE


def test_callback_context_save_get_delete():
    user_id = _make_user()
    chat_id = 1234

    assert contexts.callback_context_get_for_chat(
        user_id=user_id,
        chat_id=chat_id,
    ) is None
    assert (
        contexts.callback_context_get(
            user_id=user_id,
            chat_id=chat_id,
            context_type=CALLBACK_TYPE,
        ) is None
    )

    row = contexts.callback_context_save_state(
        user_id=user_id,
        chat_id=chat_id,
        context_type=CALLBACK_TYPE,
        state_json='{"step": 1}',
    )
    assert row.state == '{"step": 1}'
    assert row.context_type == CALLBACK_TYPE
    assert isinstance(row.last_updated_at, datetime.datetime)

    fetched = contexts.callback_context_get(
        user_id=user_id,
        chat_id=chat_id,
        context_type=CALLBACK_TYPE,
    )
    assert fetched is not None and fetched.id == row.id
    assert (
        contexts.callback_context_get_for_chat(
            user_id=user_id,
            chat_id=chat_id,
        ).id
        == row.id
    )

    # saving a different context type replaces the previous one
    row2 = contexts.callback_context_save_state(
        user_id=user_id,
        chat_id=chat_id,
        context_type=CALLBACK_TYPE_2,
        state_json='{"step": 2}',
    )
    assert row2.id != row.id
    assert (
        contexts.callback_context_get(
            user_id=user_id,
            chat_id=chat_id,
            context_type=CALLBACK_TYPE,
        ) is None
    )
    assert (
        contexts.callback_context_get_for_chat(
            user_id=user_id,
            chat_id=chat_id,
        ).id
        == row2.id
    )

    assert contexts.callback_context_delete(
        user_id=user_id,
        chat_id=chat_id,
        context_type=CALLBACK_TYPE_2,
    )
    assert not contexts.callback_context_delete(
        user_id=user_id, chat_id=chat_id, context_type=CALLBACK_TYPE_2
    )
    assert contexts.callback_context_get_for_chat(
        user_id=user_id,
        chat_id=chat_id,
    ) is None


def test_callback_context_delete_row_by_id():
    user_id = _make_user()
    row = contexts.callback_context_save_state(
        user_id=user_id,
        chat_id=4321,
        context_type=CALLBACK_TYPE,
        state_json="{}",
    )
    assert contexts.callback_context_delete_row(context_id=row.id)
    assert not contexts.callback_context_delete_row(context_id=row.id)


def test_message_context_save_get_delete():
    user_id = _make_user()
    message_id = 555

    assert (
        contexts.message_context_get_for_message(
            user_id=user_id,
            message_id=message_id,
        )
        is None
    )
    row = contexts.message_context_save_state(
        user_id=user_id,
        message_id=message_id,
        context_type=MESSAGE_TYPE,
        state_json='{"a": 1}',
    )
    assert row.context_type == MESSAGE_TYPE
    assert row.message_id == message_id
    assert (
        contexts.message_context_get(
            user_id=user_id,
            message_id=message_id,
            context_type=MESSAGE_TYPE,
        ).id
        == row.id
    )
    assert (
        contexts.message_context_get_for_message(
            user_id=user_id,
            message_id=message_id,
        ).id
        == row.id
    )

    assert contexts.message_context_delete(
        user_id=user_id,
        message_id=message_id,
        context_type=MESSAGE_TYPE,
    )
    assert not contexts.message_context_delete(
        user_id=user_id, message_id=message_id, context_type=MESSAGE_TYPE
    )
    assert (
        contexts.message_context_get_for_message(
            user_id=user_id,
            message_id=message_id,
        )
        is None
    )


def test_message_context_delete_row_by_id():
    user_id = _make_user()
    row = contexts.message_context_save_state(
        user_id=user_id,
        message_id=999,
        context_type=MESSAGE_TYPE,
        state_json="{}",
    )
    assert contexts.message_context_delete_row(context_id=row.id)
    assert not contexts.message_context_delete_row(context_id=row.id)


def test_unknown_stored_context_type_is_reported():
    """
    A row whose `context_type` this version does not know cannot be typed, so
    the read raises `UnknownContextType` carrying the row id (the callers use
    it to delete the unreadable row).
    """
    user_id = _make_user()
    assert contexts.callback_context_save_state(
        user_id=user_id,
        chat_id=77,
        context_type=CALLBACK_TYPE,
        state_json="{}",
    )
    assert contexts.message_context_save_state(
        user_id=user_id,
        message_id=78,
        context_type=MESSAGE_TYPE,
        state_json="{}",
    )
    _exec(
        "UPDATE callbackcontextstate SET context_type = 'FROM_THE_FUTURE' "
        "WHERE chat_id = 77"
    )
    _exec(
        "UPDATE messagecontextstate SET context_type = 'FROM_THE_FUTURE' "
        "WHERE message_id = 78"
    )

    # the type-filtered getters do not match the unknown value at all
    assert (
        contexts.callback_context_get(
            user_id=user_id,
            chat_id=77,
            context_type=CALLBACK_TYPE,
        ) is None
    )
    assert (
        contexts.message_context_get(
            user_id=user_id,
            message_id=78,
            context_type=MESSAGE_TYPE,
        ) is None
    )

    # the unfiltered ones read the row, and so must report what they cannot
    # type instead of handing back a half-typed row
    for factory in (
        lambda: contexts.callback_context_get_for_chat(
            user_id=user_id,
            chat_id=77,
        ),
        lambda: contexts.message_context_get_for_message(
            user_id=user_id,
            message_id=78,
        ),
    ):
        with pytest.raises(contexts.UnknownContextType) as excinfo:
            factory()
        assert excinfo.value.raw_type == "FROM_THE_FUTURE"
        assert isinstance(excinfo.value.context_id, int)

    # the ids carried by the error are enough to drop the rows
    with pytest.raises(contexts.UnknownContextType) as excinfo:
        contexts.callback_context_get_for_chat(user_id=user_id, chat_id=77)
    assert contexts.callback_context_delete_row(
        context_id=excinfo.value.context_id,
    )
    assert contexts.callback_context_get_for_chat(
        user_id=user_id,
        chat_id=77,
    ) is None

    with pytest.raises(contexts.UnknownContextType) as excinfo:
        contexts.message_context_get_for_message(
            user_id=user_id,
            message_id=78,
        )
    assert contexts.message_context_delete_row(
        context_id=excinfo.value.context_id,
    )
    assert contexts.message_context_get_for_message(
        user_id=user_id,
        message_id=78,
    ) is None


def test_prune_contexts_uses_strict_cutoff():
    """
    Both context pruners delete with a strict `last_updated_at < cutoff`.
    """
    from helpers import constants

    user_id = _make_user()
    stale = (
        backend.now()
        - constants.DELETE_CONTEXTS_BACKLOG
        - datetime.timedelta(minutes=5)
    )
    recent = backend.now()

    for chat_id, stamp in ((1, stale), (2, recent)):
        contexts.callback_context_save_state(
            user_id=user_id,
            chat_id=chat_id,
            context_type=CALLBACK_TYPE,
            state_json="{}",
        )
        _exec(
            "UPDATE callbackcontextstate SET last_updated_at = "
            f"'{stamp:%Y-%m-%d %H:%M:%S}' WHERE chat_id = {chat_id}"
        )
    for message_id, stamp in ((1, stale), (2, recent)):
        contexts.message_context_save_state(
            user_id=user_id,
            message_id=message_id,
            context_type=MESSAGE_TYPE,
            state_json="{}",
        )
        _exec(
            "UPDATE messagecontextstate SET last_updated_at = "
            f"'{stamp:%Y-%m-%d %H:%M:%S}' WHERE message_id = {message_id}"
        )

    contexts.prune_expired_callback_contexts()
    contexts.prune_expired_message_contexts()

    assert contexts.callback_context_get_for_chat(
        user_id=user_id,
        chat_id=1,
    ) is None
    assert contexts.callback_context_get_for_chat(
        user_id=user_id,
        chat_id=2,
    ) is not None
    assert contexts.message_context_get_for_message(
        user_id=user_id,
        message_id=1,
    ) is None
    assert contexts.message_context_get_for_message(
        user_id=user_id,
        message_id=2,
    ) is not None


# -------------------------------------------------------------- whitelists --

def test_chat_whitelist_roundtrip():
    user_id = _make_user()
    poll_id = _make_poll(user_id)

    assert not whitelists.chat_whitelist_is_whitelisted(
        poll_id=poll_id,
        chat_id=77,
    )
    assert whitelists.chat_whitelist_get(poll_id=poll_id, chat_id=77) is None

    row, created = whitelists.chat_whitelist_get_or_create(
        poll_id=poll_id,
        chat_id=77,
    )
    assert created is True
    assert row.broadcasted is False

    again, created_again = whitelists.chat_whitelist_get_or_create(
        poll_id=poll_id,
        chat_id=77,
    )
    assert created_again is False
    assert again.id == row.id

    assert whitelists.chat_whitelist_is_whitelisted(
        poll_id=poll_id,
        chat_id=77,
    )
    assert whitelists.chat_whitelist_get(
        poll_id=poll_id,
        chat_id=77,
    ).id == row.id

    assert whitelists.chat_whitelist_delete(poll_id=poll_id, chat_id=77)
    assert not whitelists.chat_whitelist_delete(poll_id=poll_id, chat_id=77)
    assert not whitelists.chat_whitelist_is_whitelisted(
        poll_id=poll_id,
        chat_id=77,
    )


def test_chat_whitelist_batch_insert_rejects_duplicates():
    """
    Batch inserts surface duplicate keys (only users ignores conflicts).
    """
    user_id = _make_user()
    poll_id = _make_poll(user_id)

    whitelists.chat_whitelist_batch_insert(poll_id=poll_id, chat_ids=[1, 2, 3])
    assert all(
        whitelists.chat_whitelist_is_whitelisted(
            poll_id=poll_id,
            chat_id=chat_id,
        )
        for chat_id in (1, 2, 3)
    )

    with pytest.raises(Exception):
        whitelists.chat_whitelist_batch_insert(
            poll_id=poll_id,
            chat_ids=[3, 4],
        )
    assert not whitelists.chat_whitelist_is_whitelisted(
        poll_id=poll_id,
        chat_id=4,
    )


def test_username_whitelist_roundtrip():
    user_id = _make_user()
    poll_id = _make_poll(user_id)

    whitelists.username_whitelist_batch_insert(
        poll_id=poll_id, rows=[("alice", None), ("bob", user_id)]
    )
    assert whitelists.username_whitelist_usernames_for_poll(
        poll_id=poll_id,
    ) == [
        "alice", "bob"
    ]
    rows = whitelists.username_whitelist_rows_for_poll(poll_id=poll_id)
    assert [(r.username, r.user_id) for r in rows] == [
        ("alice", None), ("bob", user_id)
    ]

    alice = whitelists.username_whitelist_get(
        poll_id=poll_id,
        username="alice",
    )
    assert alice is not None and alice.user_id is None
    assert whitelists.username_whitelist_get(
        poll_id=poll_id,
        username="nobody",
    ) is None

    linked = whitelists.username_whitelist_set_user_id(
        entry_id=alice.id,
        user_id=user_id,
    )
    assert linked.user_id == user_id
    alice_row = whitelists.username_whitelist_get(
        poll_id=poll_id,
        username="alice",
    )
    assert alice_row is not None and alice_row.user_id == user_id

    created_row, created = whitelists.username_whitelist_get_or_create(
        poll_id=poll_id, username="carol"
    )
    assert created is True and created_row.user_id is None
    _same, created_again = whitelists.username_whitelist_get_or_create(
        poll_id=poll_id, username="carol"
    )
    assert created_again is False


# ------------------------------------------------------------------- users --

TELE_ID = 9_900_200_001


def test_user_get_and_missing_tele_id():
    row = users.user_create(tele_id=TELE_ID, username="alice")
    assert row.tele_id == TELE_ID
    assert row.credits == 0 and row.subscription_tier == 0
    assert row.is_deleted() is False

    assert users.user_get_by_tele_id(tele_id=TELE_ID).id == row.id
    assert users.user_get_by_id(user_id=row.id).tele_id == TELE_ID

    with pytest.raises(DoesNotExist):
        users.user_get_by_tele_id(tele_id=TELE_ID + 1)
    with pytest.raises(DoesNotExist):
        users.user_get_by_id(user_id=999_999_999)


def test_user_get_or_create_is_idempotent_and_keeps_username():
    """
    An existing row is returned untouched (`created=False`).
    """
    row, created = users.user_get_or_create(tele_id=TELE_ID, username="alice")
    assert created is True and row.username == "alice"

    again, created_again = users.user_get_or_create(
        tele_id=TELE_ID, username="someone-else"
    )
    assert created_again is False
    assert again.id == row.id
    assert again.username == "alice"

    # also works without a username (strict-mode defaults still supplied)
    bare, created_bare = users.user_get_or_create(tele_id=TELE_ID + 1)
    assert created_bare is True and bare.username is None


def test_user_upsert_username_updates_existing_row():
    row, _ = users.user_get_or_create(tele_id=TELE_ID, username="alice")

    upserted = users.user_upsert_username(tele_id=TELE_ID, username="bob")
    assert upserted.id == row.id
    assert upserted.username == "bob"
    assert upserted.credits == 0 and upserted.subscription_tier == 0

    # and inserts when the user is new
    created = users.user_upsert_username(tele_id=TELE_ID + 1, username="carol")
    assert created.tele_id == TELE_ID + 1
    assert created.username == "carol"


def test_user_select_filters():
    alice, _ = users.user_get_or_create(tele_id=TELE_ID, username="alice")
    bob, _ = users.user_get_or_create(tele_id=TELE_ID + 1, username="alice")

    assert {u.id for u in users.user_select_by_username(username="alice")} == {
        alice.id, bob.id
    }
    assert users.user_select_by_username(username="nobody") == []

    assert [u.id for u in users.user_select(tele_id=TELE_ID)] == [alice.id]
    assert {u.id for u in users.user_select(username="alice")} == {
        alice.id, bob.id
    }
    assert {
        u.id for u in users.user_select(tele_id=TELE_ID, username="alice")
    } == {alice.id}
    assert users.user_select(tele_id=TELE_ID, username="nobody") == []


def test_user_update_is_partial():
    row, _ = users.user_get_or_create(tele_id=TELE_ID, username="alice")

    updated = users.user_update(
        user_id=row.id, credits=7, subscription_tier=2, username="alicia"
    )
    assert updated.username == "alicia"
    assert updated.credits == 7
    assert updated.subscription_tier == 2
    assert updated.deleted_at is None

    # a second update must not clobber the untouched columns
    again = users.user_update(user_id=row.id, credits=9)
    assert again.credits == 9
    assert again.username == "alicia"
    assert again.subscription_tier == 2

    # `None` (and an omitted column) means "leave it alone", so clearing a
    # nullable column needs the explicit marker
    stamp = backend.now()
    soft = users.user_update(user_id=row.id, deleted_at=stamp)
    assert soft.deleted_at == stamp
    assert users.user_update(
        user_id=row.id,
        deleted_at=None,
    ).deleted_at == stamp
    cleared = users.user_update(user_id=row.id, deleted_at=users.CLEAR)
    assert cleared.deleted_at is None
    assert cleared.username == "alicia"
    assert users.user_update(
        user_id=row.id,
        username=users.CLEAR,
    ).username is None

    with pytest.raises((TypeError, ValueError)):
        users.user_update(user_id=row.id, nope="x")


def test_user_soft_delete_then_prune():
    row, _ = users.user_get_or_create(tele_id=TELE_ID, username="alice")
    keep, _ = users.user_get_or_create(tele_id=TELE_ID + 1, username="bob")

    stamp = backend.now()
    soft = users.user_soft_delete(user_id=row.id, when=stamp)
    assert soft.is_deleted() is True
    assert users.user_get_by_tele_id(tele_id=TELE_ID).is_deleted() is True

    # recent deletion: nothing pruned
    users.user_prune_deleted_users()
    assert users.user_get_by_tele_id(tele_id=TELE_ID).is_deleted() is True

    old = backend.now() - datetime.timedelta(days=60)
    users.user_update(user_id=row.id, deleted_at=old)

    users.user_prune_deleted_users()

    with pytest.raises(DoesNotExist):
        users.user_get_by_tele_id(tele_id=TELE_ID)
    assert users.user_get_by_id(user_id=keep.id).tele_id == TELE_ID + 1


def test_user_batch_insert_ignores_duplicates():
    users.user_batch_insert(rows=[(TELE_ID, "alice"), (TELE_ID + 1, None)])
    users.user_batch_insert(rows=[(TELE_ID, "alice"), (TELE_ID + 2, "carol")])

    rows = users.user_select()
    assert sorted(r.tele_id for r in rows) == [
        TELE_ID, TELE_ID + 1, TELE_ID + 2
    ]


def test_user_delete_account_cascades_and_counts_deleted_voters():
    """
    open-poll registrations are dropped and deleted_voters incremented;
    closed-poll registrations keep the row with user_id NULLed."""
    row, _ = users.user_get_or_create(tele_id=TELE_ID, username="alice")
    creator, _ = users.user_get_or_create(
        tele_id=TELE_ID + 1,
        username="creator",
    )
    user_id = row.id

    open_poll_id = _make_poll(creator.id, num_voters=1)
    closed_poll_id = _make_poll(creator.id, num_voters=1, closed=True)

    voters.poll_voters_batch_insert(poll_id=open_poll_id, user_ids=[user_id])
    voters.poll_voters_batch_insert(poll_id=closed_poll_id, user_ids=[user_id])

    users.user_delete_account(user=row)

    assert voters.poll_voters_for_poll(poll_id=open_poll_id) == []

    open_poll = polls.poll_get(poll_id=open_poll_id)
    assert open_poll.deleted_voters == 1
    assert open_poll.num_voters == 1

    closed_poll = polls.poll_get(poll_id=closed_poll_id)
    assert closed_poll.deleted_voters == 0

    closed_registrations = voters.poll_voters_for_poll(poll_id=closed_poll_id)
    assert len(closed_registrations) == 1
    assert closed_registrations[0].user_id is None

    with pytest.raises(DoesNotExist):
        users.user_get_by_tele_id(tele_id=TELE_ID)


# -------------------------------------------------------------------- misc --

def test_now_matches_backend_clock():
    now = misc.now()
    assert isinstance(now, datetime.datetime)
    assert now.tzinfo is None
    delta = abs((datetime.datetime.now() - now).total_seconds())
    assert delta < 300


# ----------------------------------------------------------------- schema --

def test_legacy_schema_upgrade_is_idempotent_and_repairs_exported_data():
    """
    A pre-port database is repaired by `upgrade_legacy_schema()`.

    Two differences from the current schema break the rust layer, and both are
    fixed by the startup upgrade: legacy `polls.close_time` is the zero date
    (diesel/chrono cannot deserialize it) and legacy `users` has no unique key
    on `tele_id` (the `ON DUPLICATE KEY` upserts then insert duplicates). The
    upgrade must also be safe to run repeatedly, since it runs on every start.
    """
    tele_id = 9_900_100_099
    creator = _make_user(tele_id=tele_id)
    open_time = backend.now()
    poll = polls.poll_create(
        desc="legacy poll",
        creator_id=creator,
        close_time=open_time + datetime.timedelta(days=1),
        open_time=open_time,
    )

    try:
        # the pre-port export: no unique/index keys, zero close_time
        _exec(
            "ALTER TABLE `users` DROP INDEX `users_tele_id`, "
            "DROP INDEX `users_username`;"
        )
        _exec(
            "SET @old_sql_mode = @@SESSION.sql_mode;"
            "SET SESSION sql_mode = 'NO_AUTO_VALUE_ON_ZERO';"
            "UPDATE `polls` SET `close_time` = '0000-00-00 00:00:00' "
            f"WHERE `id` = {poll.id};"
            "SET SESSION sql_mode = @old_sql_mode;"
        )
        with pytest.raises(Exception, match="close_time"):
            polls.poll_get(poll_id=poll.id)
    finally:
        # twice, because `initialize_db()` runs this on every start; the
        # finally keeps a regression in the upgrade from breaking later tests,
        # which rely on the unique key existing
        schema.upgrade_legacy_schema()
        schema.upgrade_legacy_schema()

    repaired = polls.poll_get(poll_id=poll.id)
    assert repaired.close_time == open_time + datetime.timedelta(days=1)

    existing, created = users.user_get_or_create(
        tele_id=tele_id,
        username="ignored",
    )
    assert created is False
    assert existing.id == creator
    assert len(users.user_select(tele_id=tele_id)) == 1


# ------------------------------------------------------------------- polls --

def _make_poll_options(poll_id: int, names) -> list:
    return [
        options.poll_option_create(
            poll_id=poll_id,
            option_name=name,
            option_number=number,
        )
        for number, name in enumerate(names, start=1)
    ]


def test_poll_create_and_read():
    creator = _make_user()
    close_time = backend.now() + datetime.timedelta(days=2)
    open_time = backend.now()

    poll = polls.poll_create(
        desc="best pizza?",
        creator_id=creator,
        close_time=close_time,
        open_time=open_time,
        max_voters=7,
        open_registration=True,
    )
    assert poll.desc == "best pizza?" and poll.question == "best pizza?"
    assert poll.creator_id == creator
    assert poll.closed is False
    assert poll.open_registration is True
    assert poll.auto_refill is False and poll.vote_algorithm == 0
    assert poll.max_voters == 7
    assert (poll.num_voters, poll.num_votes, poll.deleted_voters) == (0, 0, 0)
    assert poll.num_active_voters == 0
    assert isinstance(poll.close_time, datetime.datetime)
    assert poll.get_creator_id() == creator

    assert polls.poll_get(poll_id=poll.id) == poll
    assert polls.poll_get_or_none(poll_id=poll.id).id == poll.id
    assert polls.poll_get_or_none(poll_id=999_999) is None

    meta = polls.poll_read_poll_metadata(poll_id=poll.id)
    assert meta.id == poll.id and meta.question == "best pizza?"
    assert meta.max_voters == 7
    assert meta.open_registration is True and meta.closed is False
    assert meta.num_active_voters == 0

    closed_res = polls.poll_get_is_closed(poll_id=poll.id)
    assert closed_res.is_ok() and closed_res.unwrap() is False
    missing = polls.poll_get_is_closed(poll_id=999_999)
    assert missing.is_err() and missing.unwrap_err() is None


def test_poll_create_many_and_owned():
    creator = _make_user()
    other = _make_user(tele_id=9_900_100_002)
    close_time = backend.now() + datetime.timedelta(days=1)
    open_time = backend.now()

    created = polls.poll_create_many(
        rows=[
            ("p1", creator, open_time, close_time, 0, False, 5, False),
            ("p2", creator, open_time, close_time, 1, True, 6, False),
            ("p3", other, open_time, close_time, 0, False, 5, False),
        ]
    )
    assert created == 3

    owned = polls.poll_owned_polls(user_id=creator)
    assert {p.desc for p in owned} == {"p1", "p2"}
    assert polls.poll_count_polls_created(user_id=creator) == 2
    assert polls.poll_count_polls_created(user_id=other) == 1
    assert polls.poll_create_many(rows=[]) == 0


def test_poll_ownership_and_partial_update():
    creator = _make_user()
    other = _make_user(tele_id=9_900_100_002)
    poll = polls.poll_create(
        desc="owned",
        creator_id=creator,
        close_time=backend.now() + datetime.timedelta(days=1),
    )

    as_creator = polls.poll_get_as_creator(poll_id=poll.id, user_id=creator)
    assert as_creator.is_ok() and as_creator.unwrap().id == poll.id

    denied = polls.poll_get_as_creator(poll_id=poll.id, user_id=other)
    assert denied.is_err() and isinstance(denied.unwrap_err(), DoesNotExist)
    assert polls.poll_get_or_none_by_creator(
        poll_id=poll.id,
        creator_id=other,
    ) is None
    assert polls.poll_get_or_none_by_creator(
        poll_id=poll.id,
        creator_id=creator,
    ).id == poll.id

    updated = polls.poll_update(poll_id=poll.id, desc="renamed", max_voters=42)
    assert updated.desc == "renamed" and updated.max_voters == 42
    # untouched columns survive a partial update
    again = polls.poll_update(poll_id=poll.id, num_voters=3, deleted_voters=1)
    assert (again.num_voters, again.deleted_voters) == (3, 1)
    assert again.desc == "renamed" and again.max_voters == 42
    assert again.num_active_voters == 2

    with pytest.raises((TypeError, ValueError)):
        polls.poll_update(poll_id=poll.id, nope="x")
    with pytest.raises(DoesNotExist):
        polls.poll_update(poll_id=999_999, desc="gone")


def test_poll_counters_closed_and_status_flip():
    creator = _make_user()
    poll = polls.poll_create(
        desc="counters",
        creator_id=creator,
        close_time=backend.now() + datetime.timedelta(days=1),
    )

    polls.poll_bump_num_voters(poll_id=poll.id)
    polls.poll_bump_num_voters(poll_id=poll.id)
    polls.poll_bump_num_votes(poll_id=poll.id)
    polls.poll_bump_deleted_voters(poll_id=poll.id)
    row = polls.poll_get(poll_id=poll.id)
    assert (row.num_voters, row.num_votes, row.deleted_voters) == (2, 1, 1)
    assert row.num_active_voters == 1

    assert polls.poll_set_closed(poll_id=poll.id, closed=True).closed is True
    assert polls.poll_get_is_closed(poll_id=poll.id).unwrap() is True

    winners.poll_winner_get_or_create(poll_id=poll.id, option_id=None)
    assert winners.poll_winner_read_id(poll_id=poll.id).unwrap() is None
    reopened = polls.poll_set_poll_status(poll_id=poll.id, closed=False)
    assert reopened.closed is False
    assert winners.poll_winner_read_id(poll_id=poll.id).is_err()

    assert polls.poll_set_poll_status(
        poll_id=poll.id,
        closed=True,
    ).closed is True


def test_poll_delete_owned_and_admin_delete():
    creator = _make_user()
    other = _make_user(tele_id=9_900_100_002)
    poll = polls.poll_create(
        desc="delete me",
        creator_id=creator,
        close_time=backend.now() + datetime.timedelta(days=1),
    )

    assert polls.poll_delete_owned(poll_id=poll.id, creator_id=other) == 0
    assert polls.poll_get(poll_id=poll.id).id == poll.id
    assert polls.poll_delete_owned(poll_id=poll.id, creator_id=creator) == 1
    assert polls.poll_get_or_none(poll_id=poll.id) is None

    admin_poll = polls.poll_create(
        desc="admin delete",
        creator_id=creator,
        close_time=backend.now() + datetime.timedelta(days=1),
    )
    assert polls.poll_delete(poll_id=admin_poll.id) == 1
    assert polls.poll_get_or_none(poll_id=admin_poll.id) is None


# ----------------------------------------------------------------- options --

def test_poll_options_are_ordered_and_addressable():
    creator = _make_user()
    poll_id = _make_poll(creator)

    assert options.poll_options_for_poll(poll_id=poll_id) == []

    # inserted out of order on purpose
    inserted = options.poll_options_batch_insert(
        poll_id=poll_id, rows=[("third", 3), ("first", 1), ("second", 2)]
    )
    assert inserted == 3

    rows = options.poll_options_for_poll(poll_id=poll_id)
    assert [r.option_name for r in rows] == ["first", "second", "third"]
    assert [r.option_number for r in rows] == [1, 2, 3]
    assert all(isinstance(r.id, int) and r.poll_id == poll_id for r in rows)

    first = rows[0]
    assert options.poll_option_get(option_id=first.id) == first
    assert options.poll_option_get_or_none(option_id=first.id) == first
    assert options.poll_option_get_or_none(option_id=999_999) is None
    with pytest.raises(DoesNotExist):
        options.poll_option_get(option_id=999_999)

    single = options.poll_option_create(
        poll_id=poll_id,
        option_name="fourth",
        option_number=4,
    )
    assert single.option_number == 4 and single.option_name == "fourth"
    assert len(options.poll_options_for_poll(poll_id=poll_id)) == 4
    assert options.poll_options_batch_insert(poll_id=poll_id, rows=[]) == 0


# ------------------------------------------------------------------ voters --

def test_poll_voter_registration_roundtrip():
    creator = _make_user()
    voter_user = _make_user(tele_id=9_900_100_003)
    poll_id = _make_poll(creator)

    assert voters.poll_voter_is_voter(
        poll_id=poll_id,
        user_id=voter_user,
    ) is False

    missing = voters.poll_voter_get(poll_id=poll_id, user_id=voter_user)
    assert missing.is_err()
    assert isinstance(missing.unwrap_err(), DoesNotExist)

    row, created = voters.poll_voter_get_or_create(
        poll_id=poll_id,
        user_id=voter_user,
    )
    assert created is True and row.user_id == voter_user and row.voted is False
    assert row.poll_id == poll_id

    again, created_again = voters.poll_voter_get_or_create(
        poll_id=poll_id,
        user_id=voter_user,
    )
    assert created_again is False and again.id == row.id

    assert voters.poll_voter_is_voter(
        poll_id=poll_id,
        user_id=voter_user,
    ) is True
    fetched = voters.poll_voter_get(poll_id=poll_id, user_id=voter_user)
    assert fetched.is_ok() and fetched.unwrap().id == row.id
    assert [v.id for v in voters.poll_voters_for_poll(
        poll_id=poll_id,
    )] == [row.id]

    voters.poll_voter_mark_voted(poll_voter_id=row.id)
    assert voters.poll_voter_get(
        poll_id=poll_id,
        user_id=voter_user,
    ).unwrap().voted is True
    assert voters.poll_has_voted(poll_id=poll_id, user_id=voter_user) is True
    assert voters.poll_has_voted(
        poll_id=poll_id,
        user_id=_make_user(9_900_100_004),
    ) is False


def test_poll_voters_batch_insert_rejects_duplicates():
    creator = _make_user()
    a = _make_user(tele_id=9_900_100_003)
    b = _make_user(tele_id=9_900_100_004)
    poll_id = _make_poll(creator)

    assert voters.poll_voters_batch_insert(
        poll_id=poll_id,
        user_ids=[a, b],
    ) == 2
    assert len(voters.poll_voters_for_poll(poll_id=poll_id)) == 2

    with pytest.raises(Exception):
        voters.poll_voters_batch_insert(
            poll_id=poll_id,
            user_ids=[b, _make_user(tele_id=9_900_100_005)],
        )
    assert len(voters.poll_voters_for_poll(poll_id=poll_id)) == 2
    assert voters.poll_voters_batch_insert(poll_id=poll_id, user_ids=[]) == 0


def test_poll_voters_with_users_handles_missing_accounts():
    creator = _make_user()
    linked = _make_user(tele_id=9_900_100_003)
    poll_id = _make_poll(creator)

    voters.poll_voters_batch_insert(poll_id=poll_id, user_ids=[linked])
    # a closed poll keeps the registration after the account is deleted; that
    # row (user_id NULL) is not producible through the api, so insert it here
    _exec(
        "INSERT INTO pollvoters (poll_id, user_id, voted) "
        f"VALUES ({poll_id}, NULL, 1)"
    )

    pairs = voters.poll_voters_with_users(poll_id=poll_id)
    assert len(pairs) == 2
    assert pairs[0][0].user_id == linked
    assert isinstance(pairs[0][1], users.UserRow)
    assert pairs[0][1].id == linked
    assert pairs[1][0].user_id is None and pairs[1][1] is None


# -------------------------------------------------------------- vote rows --

def test_vote_cast_replaces_rankings_and_counts_first_vote_only():
    creator = _make_user()
    voter_user = _make_user(tele_id=9_900_100_003)
    poll_id = _make_poll(creator)
    first, second = _make_poll_options(poll_id, ["alpha", "beta"])
    voter, _ = voters.poll_voter_get_or_create(
        poll_id=poll_id,
        user_id=voter_user,
    )

    is_first = vote_rows.vote_cast(
        poll_id=poll_id,
        poll_voter_id=voter.id,
        rows=[(first.id, None, 0), (None, -1, 1)],
    )
    assert is_first is True
    assert voters.poll_voter_get(
        poll_id=poll_id,
        user_id=voter_user,
    ).unwrap().voted is True
    assert polls.poll_get(poll_id=poll_id).num_votes == 1
    assert len(vote_rows.vote_rankings_for_poll(poll_id=poll_id)) == 2

    # re-casting replaces (not appends) and does not double count
    is_first_again = vote_rows.vote_cast(
        poll_id=poll_id,
        poll_voter_id=voter.id,
        rows=[(second.id, None, 0), (first.id, None, 1), (None, -2, 2)],
    )
    assert is_first_again is False
    assert polls.poll_get(poll_id=poll_id).num_votes == 1
    stored = vote_rows.vote_rankings_for_poll(poll_id=poll_id)
    assert [(r.option_id, r.special_value, r.ranking) for r in stored] == [
        (second.id, None, 0), (first.id, None, 1), (None, -2, 2)
    ]

    with pytest.raises(Exception):
        vote_rows.vote_cast(
            poll_id=poll_id, poll_voter_id=voter.id, rows=[(first.id, -1, 0)]
        )
    # the failed cast left the previous rankings untouched
    assert len(vote_rows.vote_rankings_for_poll(poll_id=poll_id)) == 3


def test_vote_rankings_are_ordered_by_voter_then_rank():
    creator = _make_user()
    poll_id = _make_poll(creator)
    opt_a, opt_b = _make_poll_options(poll_id, ["alpha", "beta"])

    voters_rows = [
        voters.poll_voter_get_or_create(
            poll_id=poll_id, user_id=_make_user(tele_id=9_900_100_100 + i)
        )[0]
        for i in range(2)
    ]
    # interleave the inserts so a naive id ordering would fail the assertion
    vote_rows.vote_rankings_replace(
        poll_voter_id=voters_rows[0].id,
        rows=[(opt_b.id, None, 1), (opt_a.id, None, 0)],
    )
    vote_rows.vote_rankings_replace(
        poll_voter_id=voters_rows[1].id,
        rows=[(opt_a.id, None, 0), (None, -1, 1)],
    )

    stored = vote_rows.vote_rankings_for_poll(poll_id=poll_id)
    order = [(r.poll_voter_id, r.ranking) for r in stored]
    assert order == sorted(order)
    assert [r.poll_voter_id for r in stored] == [
        voters_rows[0].id, voters_rows[0].id,
        voters_rows[1].id, voters_rows[1].id,
    ]

    assert vote_rows.vote_rankings_replace(
        poll_voter_id=voters_rows[0].id,
        rows=[],
    ) == 2
    ranked = vote_rows.vote_rankings_for_poll(poll_id=poll_id)
    assert [r.poll_voter_id for r in ranked] == [
        voters_rows[1].id, voters_rows[1].id
    ]
    assert vote_rows.vote_rankings_clear(poll_voter_id=voters_rows[1].id) == 2
    assert vote_rows.vote_rankings_for_poll(poll_id=poll_id) == []
    assert vote_rows.vote_rankings_clear(poll_voter_id=voters_rows[1].id) == 0


# ----------------------------------------------------------------- winners --

def test_poll_winner_states_roundtrip():
    creator = _make_user()
    poll_id = _make_poll(creator)
    option = _make_poll_options(poll_id, ["alpha"])[0]

    never = winners.poll_winner_read_id(poll_id=poll_id)
    assert never.is_err()
    assert isinstance(never.unwrap_err(), DoesNotExist)

    tie = winners.poll_winner_get_or_create(poll_id=poll_id, option_id=None)
    assert tie.option_id is None
    read_tie = winners.poll_winner_read_id(poll_id=poll_id)
    assert read_tie.is_ok() and read_tie.unwrap() is None

    stored = winners.poll_winner_get_or_create(
        poll_id=poll_id,
        option_id=option.id,
    )
    assert stored.id == tie.id and stored.option_id == option.id
    assert winners.poll_winner_read_id(poll_id=poll_id).unwrap() == option.id

    # overwriting is idempotent rather than a second row
    assert winners.poll_winner_get_or_create(
        poll_id=poll_id,
        option_id=None,
    ).option_id is None
    assert winners.poll_winner_read_id(poll_id=poll_id).unwrap() is None
    # ... which the delete counts below prove: two rows would return 2
    assert winners.poll_winner_delete(poll_id=poll_id) == 1
    assert winners.poll_winner_delete(poll_id=poll_id) == 0
    assert winners.poll_winner_read_id(poll_id=poll_id).is_err()
