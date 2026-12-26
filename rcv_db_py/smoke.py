"""End-to-end smoke test for the rcv_db_py extension.

Needs a scratch database with the production schema; `../scripts/devdb.sh`
boots one and exports RCV_DB_TEST_URL. Deliberately dependency-free (no
pytest) so it can run in the minimal VM.

    . ../scripts/devdb.sh && python3 smoke.py
"""

import datetime as dt
import os
import sys

import rcv_db_py as db

URL = os.environ.get("RCV_DB_TEST_URL") or os.environ.get("DATABASE_URL")
if not URL:
    sys.exit("RCV_DB_TEST_URL is not set; source ../scripts/devdb.sh first")
if "test" not in URL.rsplit("/", 1)[-1]:
    sys.exit(f"refusing to run against non-test database: {URL}")

TELE_ID = 9_800_000_123
CHAT_ID = -100_123


def cleanup(user_id=None, tele_id=TELE_ID):
    try:
        db.users_delete_account(tele_id)
    except db.NotFound:
        pass


def main() -> None:
    print("module version", db.__version__)
    db.init_pool(URL, max_size=4)
    assert db.is_pool_initialised()
    print("pool", db.pool_state())

    now = db.now()
    assert isinstance(now, dt.datetime), now

    cleanup()

    # --- users -------------------------------------------------------------
    user, created = db.users_get_or_create_by_tele_id(TELE_ID)
    assert created, "first get_or_create must report created=True"
    again, created = db.users_get_or_create_by_tele_id(TELE_ID)
    assert not created and again.id == user.id, "second call must reuse the row"
    assert (again.credits, again.subscription_tier) == (0, 0)

    user = db.users_upsert_username(TELE_ID, "alice")
    assert user.username == "alice", user
    user = db.users_update(user.id, credits=5, username="alice2")
    assert (user.credits, user.username) == (5, "alice2"), user

    user = db.users_update(user.id, deleted_at=dt.datetime(2020, 1, 1))
    assert user.is_deleted()
    user = db.users_update(user.id, deleted_at=None)
    assert not user.is_deleted(), "explicit None must clear a nullable column"

    try:
        db.users_update(user.id, nope=1)
    except TypeError as e:
        assert "nope" in str(e)
    else:
        raise AssertionError("unknown kwargs must raise TypeError")

    # --- polls / options ---------------------------------------------------
    poll = db.polls_create(
        "best fruit", user.id, now, now + dt.timedelta(days=1),
        vote_algorithm=1, max_voters=3,
    )
    assert (poll.closed, poll.num_voters, poll.num_votes) == (False, 0, 0), poll
    db.poll_options_batch_insert(poll.id, [("apple", 0), ("banana", 1), ("cherry", 2)])
    options = db.poll_options_for_poll(poll.id)
    assert [o.option_name for o in options] == ["apple", "banana", "cherry"]
    assert db.polls_count_polls_created(user.id) >= 1

    # --- whitelists --------------------------------------------------------
    db.chat_whitelist_batch_insert(poll.id, [CHAT_ID])
    assert db.chat_whitelist_is_whitelisted(poll.id, CHAT_ID)
    db.username_whitelist_batch_insert(poll.id, [("bob", None)])
    entry, created = db.username_whitelist_get_or_create(poll.id, "bob")
    assert not created and entry.user_id is None, entry
    entry = db.username_whitelist_set_user_id(entry.id, user.id)
    assert entry.user_id == user.id
    assert db.username_whitelist_usernames_for_poll(poll.id) == ["bob"]

    # --- vote path ---------------------------------------------------------
    voter, created = db.poll_voter_get_or_create(poll.id, user.id)
    assert created and not voter.voted
    assert not db.has_voted(poll.id, user.id)

    ranked = [(options[1].id, None, 0), (options[0].id, None, 1)]
    assert db.cast_vote(poll.id, voter.id, ranked) is True, "first vote"
    assert db.has_voted(poll.id, user.id)
    assert db.cast_vote(poll.id, voter.id, [(options[2].id, None, 0)]) is False, (
        "second vote must not count as first"
    )

    rows = db.vote_rankings_for_poll(poll.id)
    assert [(r.poll_voter_id, r.ranking) for r in rows] == [(voter.id, 0)], rows
    assert db.polls_get(poll.id).num_votes == 1

    db.polls_bump_num_voters(poll.id)
    meta = db.polls_read_poll_metadata(poll.id)
    assert meta.num_active_voters == meta.num_voters - meta.num_deleted == 1, meta

    # --- winners -----------------------------------------------------------
    db.poll_winner_save(poll.id, options[2].id)
    assert db.poll_winner_read_id(poll.id) == options[2].id
    db.poll_winner_save(poll.id, None)          # idempotent on poll_id, records tie
    assert db.poll_winner_read_id(poll.id) is None
    db.polls_set_poll_status(poll.id, True)     # closes *and* drops the winner
    assert db.polls_get(poll.id).closed
    try:
        db.poll_winner_read_id(poll.id)
    except db.NotFound:
        pass
    else:
        raise AssertionError("closing a poll must clear the cached winner")

    # --- contexts ----------------------------------------------------------
    db.callback_context_save_state(user.id, CHAT_ID, "POLL_CREATION", '{"step": 1}')
    assert db.callback_context_get(user.id, CHAT_ID, "POLL_CREATION").state == '{"step": 1}'
    assert db.callback_context_delete(user.id, CHAT_ID, "POLL_CREATION") is True
    assert db.callback_context_delete(user.id, CHAT_ID, "POLL_CREATION") is False
    db.message_context_save_state(user.id, 42, "VOTE", '{"a": 1}')
    assert db.message_context_get(user.id, 42, "VOTE").state == '{"a": 1}'
    assert db.message_context_delete(user.id, 42, "VOTE") is True
    try:
        db.callback_context_get(user.id, CHAT_ID, "NOT_A_TYPE")
    except db.InternalError:
        pass
    else:
        raise AssertionError("unknown context_type must raise")

    # --- payments / support ------------------------------------------------
    payment = db.payment_create(user.id, 500, "charge-x", "payload")
    assert (payment.paid, payment.amount) == (False, 500), payment
    payment = db.payment_update(payment.id, paid=True, amount=500, refund_amount=0)
    assert payment.paid
    assert [p.id for p in db.payment_list_by_user(user.id)] == [payment.id]

    ticket = db.support_ticket_create("help me", is_payment_support=True)
    assert not ticket.resolved
    assert ticket.id in [t.id for t in db.support_ticket_list()]

    # --- cascade -----------------------------------------------------------
    db.users_delete_account(TELE_ID)
    try:
        db.users_get_by_tele_id(TELE_ID)
    except db.NotFound:
        pass
    else:
        raise AssertionError("delete_account did not delete the user")
    assert db.polls_get_or_none(poll.id) is None, "poll must cascade with its creator"
    print("all smoke checks passed")


if __name__ == "__main__":
    main()
