"""End-to-end smoke test for the rcv_db_py extension.

Needs a scratch database with the production schema; `../scripts/devdb.sh`
boots one and exports RCV_DB_TEST_URL. Deliberately dependency-free (no
pytest) so it can run in the minimal VM.

    . ../scripts/devdb.sh && PYTHONPATH=.. python3 smoke.py

`PYTHONPATH=..` is what makes both the built `rcv_db_py.so` and the
repository's `process_env` module importable from this directory.
"""

import datetime as dt

import rcv_db_py as db
from process_env import exit_with, first_env

URL = first_env("RCV_DB_TEST_URL", "DATABASE_URL")
if not URL:
    exit_with("RCV_DB_TEST_URL is not set; source ../scripts/devdb.sh first")
if "test" not in URL.rsplit("/", 1)[-1]:
    exit_with(f"refusing to run against non-test database: {URL}")

TELE_ID = 9_800_000_123
CHAT_ID = -100_123

# The functions live on the bridge handle rather than the module (see
# src/lib.rs); `db` is still used for the exceptions and `__version__`.
h = db.Db()


def cleanup(user_id=None, tele_id=TELE_ID):
    try:
        h.users_delete_account(tele_id=tele_id)
    except db.NotFound:
        pass


def main() -> None:
    print("module version", db.__version__)
    h.init_pool(url=URL, max_size=4)
    assert h.is_pool_initialised()
    print("pool", h.pool_state())

    now = h.now()
    assert isinstance(now, dt.datetime), now

    cleanup()

    # --- users -------------------------------------------------------------
    user, created = h.users_get_or_create_by_tele_id(tele_id=TELE_ID)
    assert created, "first get_or_create must report created=True"
    again, created = h.users_get_or_create_by_tele_id(tele_id=TELE_ID)
    assert not created and again.id == user.id, "second call must reuse the row"
    assert (again.credits, again.subscription_tier) == (0, 0)

    user = h.users_upsert_username(tele_id=TELE_ID, username="alice")
    assert user.username == "alice", user
    user = h.users_update(
        user_id=user.id,
        update=db.UserUpdate(credits=5, username="alice2"),
    )
    assert (user.credits, user.username) == (5, "alice2"), user

    user = h.users_update(
        user_id=user.id,
        update=db.UserUpdate(deleted_at=dt.datetime(2020, 1, 1)),
    )
    assert user.is_deleted()
    user = h.users_update(
        user_id=user.id,
        update=db.UserUpdate(deleted_at=None),
    )
    assert user.is_deleted(), "None must leave a nullable column alone"
    user = h.users_update(
        user_id=user.id,
        update=db.UserUpdate(deleted_at=db.Clear()),
    )
    assert not user.is_deleted(), "Clear() must set a nullable column to NULL"

    try:
        h.users_update(user_id=user.id, update=db.UserUpdate(nope=1))
    except TypeError as e:
        assert "nope" in str(e)
    else:
        raise AssertionError("unknown kwargs must raise TypeError")

    # --- polls / options ---------------------------------------------------
    poll = h.polls_create(
        desc="best fruit",
        creator_id=user.id,
        open_time=now,
        close_time=now + dt.timedelta(days=1),
        vote_algorithm=1,
        max_voters=3,
    )
    assert (poll.closed, poll.num_voters, poll.num_votes) == (False, 0, 0), poll
    h.poll_options_batch_insert(
        poll_id=poll.id,
        rows=[("apple", 0), ("banana", 1), ("cherry", 2)],
    )
    options = h.poll_options_for_poll(poll_id=poll.id)
    assert [o.option_name for o in options] == ["apple", "banana", "cherry"]
    assert h.polls_count_polls_created(user_id=user.id) >= 1

    # --- whitelists --------------------------------------------------------
    h.chat_whitelist_batch_insert(poll_id=poll.id, chat_ids=[CHAT_ID])
    assert h.chat_whitelist_is_whitelisted(poll_id=poll.id, chat_id=CHAT_ID)
    h.username_whitelist_batch_insert(poll_id=poll.id, rows=[("bob", None)])
    entry, created = h.username_whitelist_get_or_create(
        poll_id=poll.id,
        username="bob",
    )
    assert not created and entry.user_id is None, entry
    entry = h.username_whitelist_set_user_id(
        entry_id=entry.id,
        user_id=user.id,
    )
    assert entry.user_id == user.id
    assert h.username_whitelist_usernames_for_poll(poll_id=poll.id) == ["bob"]

    # --- vote path ---------------------------------------------------------
    voter, created = h.poll_voter_get_or_create(
        poll_id=poll.id,
        user_id=user.id,
    )
    assert created and not voter.voted
    assert not h.has_voted(poll_id=poll.id, user_id=user.id)

    ranked = [(options[1].id, None, 0), (options[0].id, None, 1)]
    assert h.cast_vote(
        poll_id=poll.id,
        poll_voter_id=voter.id,
        rows=ranked,
    ) is True, "first vote"
    assert h.has_voted(poll_id=poll.id, user_id=user.id)
    assert h.cast_vote(
        poll_id=poll.id,
        poll_voter_id=voter.id,
        rows=[(options[2].id, None, 0)],
    ) is False, (
        "second vote must not count as first"
    )

    rows = h.vote_rankings_for_poll(poll_id=poll.id)
    assert [(r.poll_voter_id, r.ranking) for r in rows] == [(voter.id, 0)], rows
    assert h.polls_get(poll_id=poll.id).num_votes == 1

    h.polls_bump_num_voters(poll_id=poll.id)
    meta = h.polls_read_poll_metadata(poll_id=poll.id)
    assert meta.num_active_voters == meta.num_voters - meta.num_deleted == 1, meta

    # --- winners -----------------------------------------------------------
    h.poll_winner_save(poll_id=poll.id, option_id=options[2].id)
    assert h.poll_winner_read_id(poll_id=poll.id) == options[2].id
    h.poll_winner_save(
        poll_id=poll.id,
        option_id=None,
    )          # idempotent on poll_id, records tie
    assert h.poll_winner_read_id(poll_id=poll.id) is None
    h.polls_set_poll_status(
        poll_id=poll.id,
        closed=True,
    )     # closes *and* drops the winner
    assert h.polls_get(poll_id=poll.id).closed
    try:
        h.poll_winner_read_id(poll_id=poll.id)
    except db.NotFound:
        pass
    else:
        raise AssertionError("closing a poll must clear the cached winner")

    # --- contexts ----------------------------------------------------------
    h.callback_context_save_state(
        user_id=user.id,
        chat_id=CHAT_ID,
        context_type="POLL_CREATION",
        state_json='{"step": 1}',
    )
    assert h.callback_context_get(
        user_id=user.id,
        chat_id=CHAT_ID,
        context_type="POLL_CREATION",
    ).state == '{"step": 1}'
    assert h.callback_context_delete(
        user_id=user.id,
        chat_id=CHAT_ID,
        context_type="POLL_CREATION",
    ) is True
    assert h.callback_context_delete(
        user_id=user.id,
        chat_id=CHAT_ID,
        context_type="POLL_CREATION",
    ) is False
    h.message_context_save_state(
        user_id=user.id,
        message_id=42,
        context_type="VOTE",
        state_json='{"a": 1}',
    )
    assert h.message_context_get(
        user_id=user.id,
        message_id=42,
        context_type="VOTE",
    ).state == '{"a": 1}'
    assert h.message_context_delete(
        user_id=user.id,
        message_id=42,
        context_type="VOTE",
    ) is True
    try:
        h.callback_context_get(
            user_id=user.id,
            chat_id=CHAT_ID,
            context_type="NOT_A_TYPE",
        )
    except db.InternalError:
        pass
    else:
        raise AssertionError("unknown context_type must raise")

    # --- payments / support ------------------------------------------------
    payment = h.payment_create(
        user_id=user.id,
        amount=500,
        telegram_payment_charge_id="charge-x",
        invoice_payload="payload",
    )
    assert (payment.paid, payment.amount) == (False, 500), payment
    payment = h.payment_update(
        payment_id=payment.id,
        update=db.PaymentUpdate(paid=True, amount=500, refund_amount=0),
    )
    assert payment.paid
    assert [p.id for p in h.payment_list_by_user(
        user_id=user.id,
    )] == [payment.id]

    ticket = h.support_ticket_create(info="help me", is_payment_support=True)
    assert not ticket.resolved
    assert ticket.id in [t.id for t in h.support_ticket_list()]

    # --- cascade -----------------------------------------------------------
    h.users_delete_account(tele_id=TELE_ID)
    try:
        h.users_get_by_tele_id(tele_id=TELE_ID)
    except db.NotFound:
        pass
    else:
        raise AssertionError("delete_account did not delete the user")
    assert h.polls_get_or_none(
        poll_id=poll.id,
    ) is None, "poll must cascade with its creator"
    print("all smoke checks passed")


if __name__ == "__main__":
    main()
