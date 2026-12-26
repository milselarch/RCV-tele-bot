//! Integration tests for `rcv_db` against a live MariaDB.
//!
//! ```sh
//! RCV_DB_TEST_URL='mysql://rcv:rcv@127.0.0.1:3306/rcv_test' cargo test
//! ```
//!
//! See `tests/support/mod.rs` for the harness contract (hard failure when the
//! env var is missing, database-name guard, schema rebuilt from the real
//! production DDL).

mod support;

use chrono::Duration;
use diesel::prelude::*;
use rcv_db::prelude::*;

use support::{acquire, backdate, count_rows};

fn ts(offset_days: i64) -> chrono::NaiveDateTime {
    now() + Duration::days(offset_days)
}

fn user_with(conn: &mut diesel::mysql::MysqlConnection, tele_id: i64) -> i64 {
    users::get_or_create_by_tele_id(conn, tele_id, None).unwrap().0.id
}

fn poll_with(conn: &mut diesel::mysql::MysqlConnection, creator: i64, closed: bool) -> i32 {
    let mut new = NewPoll::new("Which topping?", creator, ts(0), ts(7));
    new.closed = closed;
    polls::create(conn, &new).unwrap().id
}

// ===========================================================================
// users
// ===========================================================================

#[test]
fn users_get_or_create_is_idempotent_and_supplies_strict_mode_defaults() {
    let (_g, mut conn) = acquire();

    let (first, created) = users::get_or_create_by_tele_id(&mut conn, 1001, None).unwrap();
    assert!(created, "first get_or_create must report created");
    // `credits`/`subscription_tier` have no DB default: if the insert omitted
    // them this would have failed under STRICT_TRANS_TABLES.
    assert_eq!(first.credits, 0);
    assert_eq!(first.subscription_tier, 0);
    assert_eq!(first.username, None);
    assert!(!first.is_deleted());

    let (second, created) = users::get_or_create_by_tele_id(&mut conn, 1001, None).unwrap();
    assert!(!created, "second get_or_create must report existing");
    assert_eq!(first.id, second.id);
    assert_eq!(count_rows(&mut conn, "SELECT COUNT(*) AS n FROM users"), 1);

    // Unknown tele_id is a NotFound, not a silent zero row.
    assert!(users::get_by_tele_id(&mut conn, 999_999).unwrap_err().is_not_found());
}

#[test]
fn users_upsert_username_is_a_real_upsert() {
    let (_g, mut conn) = acquire();

    // Path 1: new user, created wholesale by the upsert.
    let created = users::upsert_username(&mut conn, 2001, "alice").unwrap();
    assert_eq!(created.username.as_deref(), Some("alice"));
    assert_eq!(created.credits, 0);
    assert_eq!(created.subscription_tier, 0);

    // Give the row distinguishing values, then confirm the upsert only
    // touches `username` and does not clobber them.
    users::update(
        &mut conn,
        created.id,
        &UserUpdate { credits: Some(42), subscription_tier: Some(2), ..Default::default() },
    )
    .unwrap();

    let renamed = users::upsert_username(&mut conn, 2001, "alice2").unwrap();
    assert_eq!(renamed.id, created.id);
    assert_eq!(renamed.username.as_deref(), Some("alice2"));
    assert_eq!(renamed.credits, 42, "upsert must not reset credits");
    assert_eq!(renamed.subscription_tier, 2, "upsert must not reset the tier");
    assert_eq!(count_rows(&mut conn, "SELECT COUNT(*) AS n FROM users"), 1);

    // The username index is not unique, so this returns every match.
    users::get_or_create_by_tele_id(&mut conn, 2002, None).unwrap();
    users::upsert_username(&mut conn, 2002, "alice2").unwrap();
    let matches = users::select_by_username(&mut conn, "alice2").unwrap();
    assert_eq!(matches.len(), 2);
}

#[test]
fn users_update_skips_absent_fields_and_can_clear_nullable_ones() {
    let (_g, mut conn) = acquire();
    let id = user_with(&mut conn, 3001);
    users::upsert_username(&mut conn, 3001, "bob").unwrap();

    // Only `credits` present: everything else untouched.
    let u = users::update(&mut conn, id, &UserUpdate { credits: Some(7), ..Default::default() })
        .unwrap();
    assert_eq!(u.credits, 7);
    assert_eq!(u.username.as_deref(), Some("bob"));
    assert_eq!(u.subscription_tier, 0);

    // `Some(None)` = explicitly set the nullable column to NULL.
    let u = users::update(
        &mut conn,
        id,
        &UserUpdate { username: Some(None), ..Default::default() },
    )
    .unwrap();
    assert_eq!(u.username, None);

    let deleted_at = ts(-1);
    let u = users::update(
        &mut conn,
        id,
        &UserUpdate { deleted_at: Some(Some(deleted_at)), ..Default::default() },
    )
    .unwrap();
    assert!(u.is_deleted());
    assert_eq!(u.deleted_at, Some(deleted_at));
    assert_eq!(u.subscription_tier_enum().unwrap(), SubscriptionTiers::Free);

    let u = users::update(
        &mut conn,
        id,
        &UserUpdate { deleted_at: Some(None), ..Default::default() },
    )
    .unwrap();
    assert!(!u.is_deleted());

    // Updating a missing row must be NotFound, not a silent no-op.
    assert!(users::update(&mut conn, 424_242, &UserUpdate::default())
        .unwrap_err()
        .is_not_found());
}

#[test]
fn users_batch_insert_skips_duplicate_tele_ids() {
    let (_g, mut conn) = acquire();
    user_with(&mut conn, 4001);

    users::batch_insert(
        &mut conn,
        &[
            NewUser::new(4001, None), // duplicate, skipped
            NewUser::new(4002, Some("carl".into())),
        ],
    )
    .unwrap();

    assert_eq!(users::select_by_username(&mut conn, "carl").unwrap().len(), 1);
    // The pre-existing row is untouched, not duplicated or rewritten.
    let existing = users::get_by_tele_id(&mut conn, 4001).unwrap();
    assert_eq!(existing.username, None);
    assert_eq!(count_rows(&mut conn, "SELECT COUNT(*) AS n FROM users"), 2);
}

#[test]
fn users_select_by_tele_ids_is_one_statement_and_skips_absent_ids() {
    let (_g, mut conn) = acquire();
    user_with(&mut conn, 4101);
    user_with(&mut conn, 4102);
    user_with(&mut conn, 4103);

    let found = users::select_by_tele_ids(&mut conn, &[4102, 4103, 9999]).unwrap();
    let mut tele_ids: Vec<i64> = found.iter().map(|u| u.tele_id).collect();
    tele_ids.sort_unstable();
    assert_eq!(tele_ids, vec![4102, 4103]);

    // The empty case must not turn into `IN ()` (a SQL syntax error).
    assert!(users::select_by_tele_ids(&mut conn, &[]).unwrap().is_empty());
}

#[test]
fn users_prune_deleted_users_respects_the_28_day_backlog() {
    let (_g, mut conn) = acquire();
    let fresh = user_with(&mut conn, 5001);
    let stale = user_with(&mut conn, 5002);

    users::update(
        &mut conn,
        fresh,
        &UserUpdate { deleted_at: Some(Some(now() - Duration::days(1))), ..Default::default() },
    )
    .unwrap();
    users::update(
        &mut conn,
        stale,
        &UserUpdate { deleted_at: Some(Some(now() - Duration::days(29))), ..Default::default() },
    )
    .unwrap();

    users::prune_deleted_users(&mut conn).unwrap();
    assert!(users::get_by_tele_id(&mut conn, 5001).is_ok(), "recently deleted survives");
    assert!(users::get_by_tele_id(&mut conn, 5002).unwrap_err().is_not_found());
}

// ===========================================================================
// polls
// ===========================================================================

#[test]
fn polls_create_applies_production_defaults() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 6001);

    let poll = polls::create(&mut conn, &NewPoll::new("Best topping?", creator, ts(0), ts(7)))
        .expect("create must supply every NOT NULL column without a DB default");

    assert!(!poll.closed);
    assert!(!poll.open_registration);
    assert!(!poll.auto_refill);
    assert_eq!(poll.vote_algorithm, 0);
    assert_eq!(poll.max_voters, 10);
    assert_eq!(poll.num_voters, 0);
    assert_eq!(poll.num_votes, 0);
    assert_eq!(poll.deleted_voters, 0);
    // Round-trips through the DB unchanged.
    assert_eq!(polls::get(&mut conn, poll.id).unwrap(), poll);
}

#[test]
fn polls_metadata_matches_the_python_contract() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 6101);
    let poll_id = poll_with(&mut conn, creator, false);

    polls::bump_num_voters(&mut conn, poll_id).unwrap();
    polls::bump_num_voters(&mut conn, poll_id).unwrap();
    polls::bump_num_voters(&mut conn, poll_id).unwrap();
    polls::bump_deleted_voters(&mut conn, poll_id).unwrap();
    polls::bump_num_votes(&mut conn, poll_id).unwrap();

    let meta = polls::read_poll_metadata(&mut conn, poll_id).unwrap();
    assert_eq!(meta.question, "Which topping?");
    assert_eq!(meta.num_voters, 3);
    assert_eq!(meta.num_deleted, 1);
    // The whole point: active voters exclude soft-deleted ones.
    assert_eq!(meta.num_active_voters, 2);
    assert_eq!(meta.num_votes, 1);
    assert_eq!(meta.max_voters, 10);
    assert!(!meta.open_registration);
    assert!(!meta.closed);

    assert!(polls::read_poll_metadata(&mut conn, 999_999).unwrap_err().is_not_found());
}

#[test]
fn polls_partial_update_touches_only_the_given_columns() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 6201);
    let poll_id = poll_with(&mut conn, creator, false);
    polls::bump_num_voters(&mut conn, poll_id).unwrap();

    let updated = polls::update(
        &mut conn,
        poll_id,
        &PollUpdate { max_voters: Some(3), desc: Some("New title".into()), ..Default::default() },
    )
    .unwrap();
    assert_eq!(updated.max_voters, 3);
    assert_eq!(updated.desc, "New title");
    assert_eq!(updated.num_voters, 1, "untouched counter must survive");
    assert_eq!(updated.creator_id, creator);
}

#[test]
fn polls_close_reopen_and_ownership_guards() {
    let (_g, mut conn) = acquire();
    let owner = user_with(&mut conn, 6301);
    let stranger = user_with(&mut conn, 6302);
    let poll_id = poll_with(&mut conn, owner, false);

    assert!(!polls::get_is_closed(&mut conn, poll_id).unwrap());
    polls::set_closed(&mut conn, poll_id, true).unwrap();
    assert!(polls::get_is_closed(&mut conn, poll_id).unwrap());
    assert_eq!(polls::get(&mut conn, poll_id).unwrap().creator_id, owner);
    assert!(polls::get_is_closed(&mut conn, 999_999).is_err());

    // `owned_polls` / `count_polls_created` are per-creator.
    assert_eq!(polls::count_polls_created(&mut conn, owner).unwrap(), 1);
    assert_eq!(polls::owned_polls(&mut conn, stranger).unwrap().len(), 0);
    assert!(polls::get_as_creator(&mut conn, poll_id, stranger).unwrap_err().is_not_found());

    // Deleting with the wrong creator must not delete anything.
    assert_eq!(polls::delete_owned(&mut conn, poll_id, stranger).unwrap(), 0);
    assert!(polls::get(&mut conn, poll_id).is_ok());
    assert_eq!(polls::delete_owned(&mut conn, poll_id, owner).unwrap(), 1);
    assert!(polls::get(&mut conn, poll_id).unwrap_err().is_not_found());
}

#[test]
fn polls_set_poll_status_discards_a_stale_winner() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 6401);
    let poll_id = poll_with(&mut conn, creator, false);
    let option = vote_rows::options_batch_insert(
        &mut conn,
        &[NewPollOption::new(poll_id, "cheese", 1)],
    )
    .map(|_| vote_rows::options_for_poll(&mut conn, poll_id).unwrap()[0].id)
    .unwrap();

    vote_rows::save_poll_winner(&mut conn, poll_id, Some(option)).unwrap();
    assert_eq!(vote_rows::read_poll_winner_id(&mut conn, poll_id).unwrap(), Some(option));

    // Closing a poll through the admin path must clear the winner atomically,
    // otherwise a re-tally would serve the old result.
    let poll = polls::set_poll_status(&mut conn, poll_id, true).unwrap();
    assert!(poll.closed);
    assert!(
        vote_rows::read_poll_winner_id(&mut conn, poll_id).unwrap_err().is_not_found(),
        "clearing the winner must read back as \"not tallied\", not as a stored tie",
    );
    assert_eq!(count_rows(&mut conn, &format!("SELECT COUNT(*) AS n FROM pollwinners WHERE poll_id = {poll_id}")), 0);

    assert!(polls::set_poll_status(&mut conn, 999_999, true).unwrap_err().is_not_found());
}

// ===========================================================================
// options, voters, rankings, winners
// ===========================================================================

#[test]
fn options_and_voters_are_stored_with_their_not_null_defaults() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 7001);
    let poll_id = poll_with(&mut conn, creator, false);

    vote_rows::options_batch_insert(
        &mut conn,
        &[
            NewPollOption::new(poll_id, "second", 2),
            NewPollOption::new(poll_id, "first", 1),
        ],
    )
    .unwrap();
    let options = vote_rows::options_for_poll(&mut conn, poll_id).unwrap();
    assert_eq!(
        options.iter().map(|o| o.option_name.as_str()).collect::<Vec<_>>(),
        vec!["first", "second"],
        "options must come back in `option_number` order",
    );
    assert_eq!(vote_rows::option_get(&mut conn, options[0].id).unwrap().option_number, 1);

    let a = user_with(&mut conn, 7002);
    let b = user_with(&mut conn, 7003);
    vote_rows::voters_batch_insert(&mut conn, poll_id, &[a, b]).unwrap();

    let voters = vote_rows::voters_for_poll(&mut conn, poll_id).unwrap();
    assert_eq!(voters.len(), 2);
    // `voted` is NOT NULL with no DB default: if the insert omitted it this
    // would either fail under STRICT_TRANS_TABLES or silently read back as 0.
    assert!(voters.iter().all(|v| !v.voted));

    let (voter, created) = vote_rows::poll_voter_get_or_create(&mut conn, poll_id, a).unwrap();
    assert!(!created, "registration already existed");
    assert_eq!(voter.user_id, Some(a));
    assert!(!voter.voted);

    let c = user_with(&mut conn, 7004);
    let (voter_c, created) = vote_rows::poll_voter_get_or_create(&mut conn, poll_id, c).unwrap();
    assert!(created);
    assert_eq!(voter_c.user_id, Some(c));
    assert!(vote_rows::poll_voter_get(&mut conn, poll_id, 999_999).unwrap().is_none());
}

#[test]
fn cast_vote_is_atomic_and_updates_the_counters_once() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 7101);
    let poll_id = poll_with(&mut conn, creator, false);
    vote_rows::options_batch_insert(
        &mut conn,
        &[
            NewPollOption::new(poll_id, "a", 1),
            NewPollOption::new(poll_id, "b", 2),
        ],
    )
    .unwrap();
    let options = vote_rows::options_for_poll(&mut conn, poll_id).unwrap();

    let voter_a = user_with(&mut conn, 7102);
    let voter_b = user_with(&mut conn, 7103);
    let (pv_a, _) = vote_rows::poll_voter_get_or_create(&mut conn, poll_id, voter_a).unwrap();
    let (pv_b, _) = vote_rows::poll_voter_get_or_create(&mut conn, poll_id, voter_b).unwrap();

    assert!(!vote_rows::has_voted(&mut conn, poll_id, voter_a).unwrap());

    let first = vote_rows::cast_vote(
        &mut conn,
        poll_id,
        pv_a.id,
        &[
            NewVoteRanking::new(pv_a.id, Some(options[1].id), None, 1).unwrap(),
            NewVoteRanking::new(pv_a.id, Some(options[0].id), None, 2).unwrap(),
        ],
    )
    .unwrap();
    assert!(first, "first vote reports is_first_vote");
    vote_rows::cast_vote(
        &mut conn,
        poll_id,
        pv_b.id,
        &[NewVoteRanking::new(pv_b.id, None, Some(-1), 1).unwrap()],
    )
    .unwrap();

    assert!(vote_rows::has_voted(&mut conn, poll_id, voter_a).unwrap());
    let poll = polls::get(&mut conn, poll_id).unwrap();
    assert_eq!(poll.num_votes, 2);

    // Re-voting replaces the ranking set and must not double-count.
    let first = vote_rows::cast_vote(
        &mut conn,
        poll_id,
        pv_a.id,
        &[NewVoteRanking::new(pv_a.id, Some(options[0].id), None, 1).unwrap()],
    )
    .unwrap();
    assert!(!first, "second vote is not the first vote");
    assert_eq!(polls::get(&mut conn, poll_id).unwrap().num_votes, 2);
    assert_eq!(vote_rows::rankings_for_poll(&mut conn, poll_id).unwrap().len(), 2);

    // Ordering: grouped by voter, then by ranking — the tally algorithm
    // processes one voter's list at a time and flushes on voter change.
    let rows = vote_rows::rankings_for_poll(&mut conn, poll_id).unwrap();
    let keys: Vec<(i32, i32)> = rows.iter().map(|r| (r.poll_voter_id, r.ranking)).collect();
    let mut sorted = keys.clone();
    sorted.sort();
    assert_eq!(keys, sorted, "rankings must be ordered by (poll_voter_id, ranking)");
}

#[test]
fn cast_vote_rejects_invalid_rankings_before_deleting_anything() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 7201);
    let poll_id = poll_with(&mut conn, creator, false);
    vote_rows::options_batch_insert(&mut conn, &[NewPollOption::new(poll_id, "a", 1)]).unwrap();
    let option = vote_rows::options_for_poll(&mut conn, poll_id).unwrap()[0].id;

    let voter = user_with(&mut conn, 7202);
    let (pv, _) = vote_rows::poll_voter_get_or_create(&mut conn, poll_id, voter).unwrap();
    vote_rows::cast_vote(
        &mut conn,
        poll_id,
        pv.id,
        &[NewVoteRanking::new(pv.id, Some(option), None, 1).unwrap()],
    )
    .unwrap();
    assert_eq!(vote_rows::rankings_for_poll(&mut conn, poll_id).unwrap().len(), 1);

    // A ranking that sets both option_id and special_value is invalid. It must
    // be rejected without clearing the vote already on record.
    let invalid = NewVoteRanking {
        poll_voter_id: pv.id,
        option_id: Some(option),
        special_value: Some(-1),
        ranking: 1,
    };
    assert!(vote_rows::cast_vote(&mut conn, poll_id, pv.id, &[invalid]).is_err());
    assert_eq!(
        vote_rows::rankings_for_poll(&mut conn, poll_id).unwrap().len(),
        1,
        "a rejected vote must leave the previous rankings intact",
    );
    assert_eq!(polls::get(&mut conn, poll_id).unwrap().num_votes, 1);
}

#[test]
fn winner_storage_distinguishes_tie_from_not_computed() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 7301);
    let poll_id = poll_with(&mut conn, creator, false);
    vote_rows::options_batch_insert(&mut conn, &[NewPollOption::new(poll_id, "a", 1)]).unwrap();
    let option = vote_rows::options_for_poll(&mut conn, poll_id).unwrap()[0].id;

    // No row yet: nothing computed.
    assert!(
        vote_rows::read_poll_winner_id(&mut conn, poll_id).unwrap_err().is_not_found(),
        "no winner row yet == cache miss",
    );

    // Real winner.
    vote_rows::save_poll_winner(&mut conn, poll_id, Some(option)).unwrap();
    assert_eq!(vote_rows::read_poll_winner_id(&mut conn, poll_id).unwrap(), Some(option));

    // A tie stores NULL in an existing row — still "no winner", but for a
    // different reason, and it must not create a second row.
    vote_rows::save_poll_winner(&mut conn, poll_id, None).unwrap();
    assert_eq!(vote_rows::read_poll_winner_id(&mut conn, poll_id).unwrap(), None);
    assert_eq!(
        count_rows(&mut conn, &format!("SELECT COUNT(*) AS n FROM pollwinners WHERE poll_id = {poll_id}")),
        1,
        "save_poll_winner is keyed on poll_id alone",
    );

    // Recomputing overwrites rather than piling up rows.
    vote_rows::save_poll_winner(&mut conn, poll_id, Some(option)).unwrap();
    assert_eq!(vote_rows::read_poll_winner_id(&mut conn, poll_id).unwrap(), Some(option));
    assert_eq!(
        count_rows(&mut conn, &format!("SELECT COUNT(*) AS n FROM pollwinners WHERE poll_id = {poll_id}")),
        1,
    );

    vote_rows::delete_winner_for_poll(&mut conn, poll_id).unwrap();
    assert!(vote_rows::read_poll_winner_id(&mut conn, poll_id).unwrap_err().is_not_found());

    // A missing poll is an error, never conflated with "no winner".
    assert!(vote_rows::read_poll_winner_id(&mut conn, 999_999).unwrap_err().is_not_found());
}

#[test]
fn register_voter_enforces_the_limit_and_counts_only_new_registrations() {
    let (_g, mut conn) = acquire();
    let owner = user_with(&mut conn, 7101);
    let poll_id = poll_with(&mut conn, owner, false);
    polls::update(
        &mut conn,
        poll_id,
        &PollUpdate { max_voters: Some(2), ..Default::default() },
    )
    .unwrap();

    // A brand-new registration under the limit bumps `num_voters` once.
    let first = user_with(&mut conn, 7102);
    let (voter, created) =
        vote_rows::register_voter(&mut conn, poll_id, first, false, false).unwrap();
    assert!(created);
    assert_eq!(voter.poll_id, poll_id);
    assert_eq!(polls::get(&mut conn, poll_id).unwrap().num_voters, 1);

    // Re-registering the same user is a no-op, not a second vote slot.
    let (_, created) =
        vote_rows::register_voter(&mut conn, poll_id, first, false, false).unwrap();
    assert!(!created);
    assert_eq!(polls::get(&mut conn, poll_id).unwrap().num_voters, 1);

    // The second user fills the poll...
    let second = user_with(&mut conn, 7103);
    vote_rows::register_voter(&mut conn, poll_id, second, false, false).unwrap();
    assert_eq!(polls::get(&mut conn, poll_id).unwrap().num_voters, 2);

    // ...so the third is refused, and the rollback leaves no row behind.
    let third = user_with(&mut conn, 7104);
    let err = vote_rows::register_voter(&mut conn, poll_id, third, false, false)
        .unwrap_err();
    assert!(matches!(err, DbError::VoterLimitReached));
    assert!(vote_rows::poll_voter_get(&mut conn, poll_id, third).unwrap().is_none());
    assert_eq!(polls::get(&mut conn, poll_id).unwrap().num_voters, 2);

    // `from_whitelist` only changes the counting, not the limit: a whitelisted
    // registration at the limit is still refused.
    let fourth = user_with(&mut conn, 7105);
    let err = vote_rows::register_voter(&mut conn, poll_id, fourth, false, true)
        .unwrap_err();
    assert!(matches!(err, DbError::VoterLimitReached));
    assert!(vote_rows::poll_voter_get(&mut conn, poll_id, fourth).unwrap().is_none());

    // An explicitly invited (`ignore_voter_limit`) whitelist registration gets
    // through and leaves the counter alone: whitelist voters are counted when
    // they are whitelisted, not when they register.
    vote_rows::register_voter(&mut conn, poll_id, third, true, false).unwrap();
    assert_eq!(polls::get(&mut conn, poll_id).unwrap().num_voters, 3);
    vote_rows::register_voter(&mut conn, poll_id, fourth, true, true).unwrap();
    assert_eq!(polls::get(&mut conn, poll_id).unwrap().num_voters, 3);

    // A missing poll is reported as "not found", never as a limit problem.
    assert!(vote_rows::register_voter(&mut conn, 999_999, fourth, false, false)
        .unwrap_err()
        .is_not_found());
}

// ===========================================================================
// account deletion cascade
// ===========================================================================

#[test]
fn delete_account_preserves_closed_votes_and_drops_open_registrations() {
    let (_g, mut conn) = acquire();
    let owner = user_with(&mut conn, 8001);
    let leaver = user_with(&mut conn, 8002);

    // A closed poll and an open poll, both owned by `owner`, both having
    // `leaver` registered as a voter.
    let closed_poll = poll_with(&mut conn, owner, true);
    let open_poll = poll_with(&mut conn, owner, false);
    vote_rows::poll_voter_get_or_create(&mut conn, closed_poll, leaver).unwrap();
    vote_rows::poll_voter_get_or_create(&mut conn, open_poll, leaver).unwrap();
    polls::bump_num_voters(&mut conn, open_poll).unwrap();
    // A poll created *by* the leaving user, which must be deleted outright.
    let own_poll = poll_with(&mut conn, leaver, false);
    vote_rows::options_batch_insert(&mut conn, &[NewPollOption::new(own_poll, "x", 1)]).unwrap();

    let leaver_row = users::get_by_tele_id(&mut conn, 8002).unwrap();
    users::delete_account(&mut conn, &leaver_row).unwrap();

    // The user is gone.
    assert!(users::get_by_tele_id(&mut conn, 8002).unwrap_err().is_not_found());
    // Their own poll (and, by FK cascade, its options) is gone.
    assert!(polls::get(&mut conn, own_poll).unwrap_err().is_not_found());
    assert_eq!(
        count_rows(&mut conn, &format!("SELECT COUNT(*) AS n FROM polloptions WHERE poll_id = {own_poll}")),
        0,
    );

    // Closed poll: the registration survives with `user_id` NULLed so the
    // recorded vote is preserved.
    let closed_voters = vote_rows::voters_for_poll(&mut conn, closed_poll).unwrap();
    assert_eq!(closed_voters.len(), 1);
    assert_eq!(closed_voters[0].user_id, None);

    // Open poll: the registration is removed and `deleted_voters` incremented.
    assert!(vote_rows::voters_for_poll(&mut conn, open_poll).unwrap().is_empty());
    let open = polls::get(&mut conn, open_poll).unwrap();
    assert_eq!(open.deleted_voters, 1);
    assert_eq!(open.num_voters, 1);
    assert_eq!(open.num_active_voters(), 0);

    // Unrelated user and polls untouched.
    assert!(polls::get(&mut conn, closed_poll).is_ok());
    assert!(users::get_by_tele_id(&mut conn, 8001).is_ok());
}

#[test]
fn delete_account_unlinks_username_whitelist_entries() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 8101);
    let member = user_with(&mut conn, 8102);
    let poll_id = poll_with(&mut conn, creator, false);
    whitelists::usernamewhitelist_batch_insert(
        &mut conn,
        &[NewUsernameWhitelist {
            username: "ghost".into(),
            poll_id,
            user_id: Some(member),
        }],
    )
    .unwrap();

    let member_row = users::get_by_tele_id(&mut conn, 8102).unwrap();
    users::delete_account(&mut conn, &member_row).unwrap();

    let entry = whitelists::username_get(&mut conn, poll_id, "ghost").unwrap();
    assert_eq!(entry.user_id, None, "whitelist row survives, unlinked");
}

// ===========================================================================
// whitelists
// ===========================================================================

#[test]
fn chat_whitelist_round_trip_and_duplicate_handling() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 9001);
    let poll_id = poll_with(&mut conn, creator, false);

    let (row, created) = whitelists::get_or_create(&mut conn, poll_id, -100).unwrap();
    assert!(created);
    assert!(!row.broadcasted, "broadcasted has no DB default");
    assert!(whitelists::is_whitelisted(&mut conn, poll_id, -100).unwrap());

    let (again, created) = whitelists::get_or_create(&mut conn, poll_id, -100).unwrap();
    assert!(!created);
    assert_eq!(again.id, row.id);

    assert!(!whitelists::is_whitelisted(&mut conn, poll_id, -999).unwrap());
    assert!(whitelists::get(&mut conn, poll_id, -999).unwrap_err().is_not_found());

    // Plain INSERT: a duplicate must surface as an error, not be swallowed
    // (python's non-users batch inserts raise too).
    whitelists::batch_insert(&mut conn, &[NewChatWhitelist::new(poll_id, -200)]).unwrap();
    assert!(whitelists::batch_insert(&mut conn, &[NewChatWhitelist::new(poll_id, -200)]).is_err());
}

#[test]
fn username_whitelist_resolution_and_linking() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 9101);
    let poll_id = poll_with(&mut conn, creator, false);

    whitelists::usernamewhitelist_batch_insert(
        &mut conn,
        &[
            NewUsernameWhitelist { username: "u1".into(), poll_id, user_id: None },
            NewUsernameWhitelist { username: "u2".into(), poll_id, user_id: None },
        ],
    )
    .unwrap();
    assert_eq!(whitelists::usernames_for_poll(&mut conn, poll_id).unwrap(), vec!["u1", "u2"]);
    assert_eq!(whitelists::rows_for_poll(&mut conn, poll_id).unwrap().len(), 2);

    // A username can be whitelisted before the account exists.
    let entry = whitelists::username_get(&mut conn, poll_id, "u1").unwrap();
    assert_eq!(entry.user_id, None);

    let user_id = user_with(&mut conn, 9102);
    let linked = whitelists::set_user_id(&mut conn, entry.id, user_id).unwrap();
    assert_eq!(linked.user_id, Some(user_id));
    assert_eq!(
        whitelists::username_get(&mut conn, poll_id, "u1").unwrap().user_id,
        Some(user_id),
    );

    assert!(whitelists::username_get(&mut conn, poll_id, "nobody").unwrap_err().is_not_found());
    assert!(whitelists::usernamewhitelist_batch_insert(
        &mut conn,
        &[NewUsernameWhitelist { username: "u1".into(), poll_id, user_id: None }],
    )
    .is_err());
}

// ===========================================================================
// payments + support tickets
// ===========================================================================

#[test]
fn payments_create_returns_exactly_the_stored_row() {
    let (_g, mut conn) = acquire();
    let user_id = user_with(&mut conn, 10_001);

    // Both charge id and invoice payload are `NOT NULL` with no DB default, so
    // they must be supplied even when telegram has not filled them in yet.
    let created =
        payments::create(&mut conn, &NewPayment::new_with_charge(user_id, 250, "", "")).unwrap();
    assert!(!created.paid);
    assert!(!created.processed);
    assert_eq!(created.refund_amount, 0);
    assert_eq!(created.refunded_at, None);
    assert_eq!(created.telegram_payment_charge_id, "");
    assert_eq!(created.invoice_payload, "");
    // `now()` is truncated to whole seconds, so the value handed back is
    // bit-identical to what the DATETIME column stores.
    let stored = payments::get(&mut conn, created.id).unwrap();
    assert_eq!(stored, created, "returned struct must match the stored row");
    assert_eq!(created.created_at.and_utc().timestamp_subsec_nanos(), 0);

    assert_eq!(payments::list_by_user(&mut conn, user_id).unwrap().len(), 1);
    assert!(payments::get(&mut conn, 999_999).unwrap_err().is_not_found());
}

#[test]
fn payments_update_is_a_single_statement_including_null_clears() {
    let (_g, mut conn) = acquire();
    let user_id = user_with(&mut conn, 10_101);
    let payment = payments::create(
        &mut conn,
        &NewPayment::new_with_charge(user_id, 500, "charge-pending", "{}"),
    )
    .unwrap();
    assert!(!payment.paid);

    // Settle: paid + processed + charge id in one call.
    let settled = payments::update(
        &mut conn,
        payment.id,
        &PaymentUpdate {
            telegram_payment_charge_id: Some("charge-1".into()),
            paid: Some(true),
            processed: Some(true),
            ..Default::default()
        },
    )
    .unwrap();
    assert!(settled.paid);
    assert!(settled.processed);
    assert_eq!(settled.telegram_payment_charge_id, "charge-1");

    // Refund: set the timestamp, then clear it back to NULL via Some(None).
    let refunded_at = now();
    let refunded = payments::update(
        &mut conn,
        payment.id,
        &PaymentUpdate {
            refunded_at: Some(Some(refunded_at)),
            refund_amount: Some(500),
            ..Default::default()
        },
    )
    .unwrap();
    assert_eq!(refunded.refunded_at, Some(refunded_at));
    assert_eq!(refunded.refund_amount, 500);
    assert!(refunded.paid, "unrelated columns must be preserved");

    let cleared = payments::update(
        &mut conn,
        payment.id,
        &PaymentUpdate { refunded_at: Some(None), ..Default::default() },
    )
    .unwrap();
    assert_eq!(cleared.refunded_at, None);

    assert!(payments::update(&mut conn, 999_999, &PaymentUpdate::default())
        .unwrap_err()
        .is_not_found());
}

#[test]
fn payments_prune_expired_only_removes_old_unpaid_receipts() {
    let (_g, mut conn) = acquire();
    let user_id = user_with(&mut conn, 10_201);

    let old_unpaid =
        payments::create(&mut conn, &NewPayment::new_with_charge(user_id, 100, "c-old", "")).unwrap();
    let old_paid =
        payments::create(&mut conn, &NewPayment::new_with_charge(user_id, 200, "c-paid", "")).unwrap();
    let fresh_unpaid =
        payments::create(&mut conn, &NewPayment::new_with_charge(user_id, 300, "c-new", "")).unwrap();

    backdate(&mut conn, "payments", "created_at", old_unpaid.id as i64, now() - Duration::hours(49));
    backdate(&mut conn, "payments", "created_at", old_paid.id as i64, now() - Duration::hours(49));
    payments::update(&mut conn, old_paid.id, &PaymentUpdate { paid: Some(true), ..Default::default() })
        .unwrap();

    payments::prune_expired(&mut conn).unwrap();

    assert!(payments::get(&mut conn, old_unpaid.id).unwrap_err().is_not_found(), "49h unpaid receipt is pruned");
    assert!(payments::get(&mut conn, old_paid.id).is_ok(), "paid receipts are never pruned");
    assert!(payments::get(&mut conn, fresh_unpaid.id).is_ok(), "fresh receipts are kept");
}

#[test]
fn apply_voter_increase_raises_the_limit_and_marks_the_receipt() {
    let (_g, mut conn) = acquire();
    let user_id = user_with(&mut conn, 10_301);
    let poll = polls::create(
        &mut conn,
        &NewPoll::new("Which topping?", user_id, ts(0), ts(7)),
    )
    .unwrap();
    assert_eq!(poll.max_voters, 10, "NewPoll default");

    let receipt = payments::create(
        &mut conn,
        &NewPayment::new_with_charge(user_id, 250, "charge-increase", "{}"),
    )
    .unwrap();
    assert!(!receipt.processed);

    let applied = payments::apply_voter_increase(&mut conn, poll.id, receipt.id, 6).unwrap();
    assert_eq!(applied.initial_max_voters, 10);
    assert_eq!(applied.new_max_voters, 16);
    assert!(applied.receipt.processed, "receipt must be marked processed");
    assert_eq!(applied.receipt.id, receipt.id);
    assert!(!applied.receipt.paid, "unrelated columns stay as they were");

    // Both writes are durable, not just the returned structs.
    assert_eq!(polls::get(&mut conn, poll.id).unwrap().max_voters, 16);
    assert!(payments::get(&mut conn, receipt.id).unwrap().processed);

    // A second increase stacks on top of the first.
    let again = payments::apply_voter_increase(&mut conn, poll.id, receipt.id, 4).unwrap();
    assert_eq!(again.initial_max_voters, 16);
    assert_eq!(again.new_max_voters, 20);
    assert_eq!(polls::get(&mut conn, poll.id).unwrap().max_voters, 20);
}

#[test]
fn apply_voter_increase_rolls_back_when_either_write_fails() {
    let (_g, mut conn) = acquire();
    let user_id = user_with(&mut conn, 10_401);
    let poll = polls::create(
        &mut conn,
        &NewPoll::new("Which topping?", user_id, ts(0), ts(7)),
    )
    .unwrap();
    let receipt = payments::create(
        &mut conn,
        &NewPayment::new_with_charge(user_id, 100, "charge-rollback", "{}"),
    )
    .unwrap();

    // Unknown payment: the `polls` update already ran, so it must be undone
    // or the poll would grow a voter limit nobody paid for.
    let err = payments::apply_voter_increase(&mut conn, poll.id, 999_999, 5).unwrap_err();
    assert!(err.is_not_found(), "a missing receipt is NotFound, got {err:?}");
    assert_eq!(
        polls::get(&mut conn, poll.id).unwrap().max_voters,
        10,
        "the voter-limit bump must be rolled back with the failed receipt update"
    );

    // Unknown poll: the receipt must not be marked processed.
    let err = payments::apply_voter_increase(&mut conn, 999_999, receipt.id, 5).unwrap_err();
    assert!(err.is_not_found(), "a missing poll is NotFound, got {err:?}");
    assert!(!payments::get(&mut conn, receipt.id).unwrap().processed);
}

#[test]
fn support_tickets_default_to_unresolved() {
    let (_g, mut conn) = acquire();

    let ticket = payments::create_support_ticket(
        &mut conn,
        &NewSupportTicket::new("help me".into(), true),
    )
    .unwrap();
    assert!(!ticket.resolved, "resolved has no DB default and starts false");
    assert!(ticket.is_payment_support);
    assert_eq!(payments::get_support_ticket(&mut conn, ticket.id).unwrap(), ticket);

    payments::create_support_ticket(&mut conn, &NewSupportTicket::new("other".into(), false))
        .unwrap();
    assert_eq!(payments::list_support_tickets(&mut conn, None).unwrap().len(), 2);
    assert_eq!(payments::list_support_tickets(&mut conn, Some(false)).unwrap().len(), 2);
    assert_eq!(payments::list_support_tickets(&mut conn, Some(true)).unwrap().len(), 0);
    assert!(payments::get_support_ticket(&mut conn, 999_999).unwrap_err().is_not_found());
}

// ===========================================================================
// context state
// ===========================================================================

#[test]
fn callback_context_save_state_replaces_other_context_types() {
    let (_g, mut conn) = acquire();
    let user_id = user_with(&mut conn, 11_001);

    let saved = contexts::callback_save_state(
        &mut conn,
        user_id,
        -500,
        ChatContextType::PollCreation,
        r#"{"step":1}"#,
    )
    .unwrap();
    assert_eq!(saved.state, r#"{"step":1}"#);
    assert_eq!(saved.context_type, ChatContextType::PollCreation.as_db_str());

    // Re-saving the same type updates in place.
    let updated = contexts::callback_save_state(
        &mut conn,
        user_id,
        -500,
        ChatContextType::PollCreation,
        r#"{"step":2}"#,
    )
    .unwrap();
    assert_eq!(updated.id, saved.id);
    assert_eq!(updated.state, r#"{"step":2}"#);
    assert!(updated.last_updated_at >= saved.last_updated_at);
    assert_eq!(
        count_rows(&mut conn, &format!("SELECT COUNT(*) AS n FROM callbackcontextstate WHERE user_id = {user_id}")),
        1,
    );

    // Switching context type in the same chat discards the previous one —
    // this is why a UNIQUE(user_id, chat_id) index must NOT exist.
    contexts::callback_save_state(
        &mut conn,
        user_id,
        -500,
        ChatContextType::IncreaseMaxVoters,
        r#"{"step":1}"#,
    )
    .unwrap();
    assert_eq!(
        count_rows(&mut conn, &format!("SELECT COUNT(*) AS n FROM callbackcontextstate WHERE user_id = {user_id}")),
        1,
    );
    assert!(contexts::callback_get(&mut conn, user_id, -500, ChatContextType::PollCreation)
        .unwrap_err()
        .is_not_found());
    assert!(contexts::callback_get(
        &mut conn,
        user_id,
        -500,
        ChatContextType::IncreaseMaxVoters
    )
    .is_ok());

    assert!(contexts::callback_delete_context(
        &mut conn,
        user_id,
        -500,
        ChatContextType::IncreaseMaxVoters
    )
    .unwrap());
    assert!(!contexts::callback_delete_context(
        &mut conn,
        user_id,
        -500,
        ChatContextType::IncreaseMaxVoters
    )
    .unwrap());
}

#[test]
fn message_context_save_state_keeps_other_types() {
    let (_g, mut conn) = acquire();
    let user_id = user_with(&mut conn, 11_101);

    contexts::message_save_state(&mut conn, user_id, 1, MessageContextType::Vote, r#"{"a":1}"#)
        .unwrap();
    contexts::message_save_state(&mut conn, user_id, 2, MessageContextType::Vote, r#"{"a":2}"#)
        .unwrap();
    // Unlike the callback variant there is no cleanup step, so both survive.
    assert_eq!(
        count_rows(&mut conn, &format!("SELECT COUNT(*) AS n FROM messagecontextstate WHERE user_id = {user_id}")),
        2,
    );

    let row = contexts::message_get(&mut conn, user_id, 1, MessageContextType::Vote).unwrap();
    assert_eq!(row.state, r#"{"a":1}"#);
    assert_eq!(row.message_id, 1);

    assert!(contexts::message_delete_context(&mut conn, user_id, 1, MessageContextType::Vote).unwrap());
    assert!(!contexts::message_delete_context(&mut conn, user_id, 1, MessageContextType::Vote).unwrap());
}

#[test]
fn context_pruning_uses_the_two_hour_backlog() {
    let (_g, mut conn) = acquire();
    let user_id = user_with(&mut conn, 11_201);

    let stale_cb = contexts::callback_save_state(
        &mut conn,
        user_id,
        -600,
        ChatContextType::Vote,
        "{}",
    )
    .unwrap();
    let fresh_cb =
        contexts::callback_save_state(&mut conn, user_id, -601, ChatContextType::Vote, "{}").unwrap();
    backdate(
        &mut conn,
        "callbackcontextstate",
        "last_updated_at",
        stale_cb.id,
        now() - Duration::hours(3),
    );

    let stale_msg =
        contexts::message_save_state(&mut conn, user_id, 10, MessageContextType::Vote, "{}").unwrap();
    let fresh_msg =
        contexts::message_save_state(&mut conn, user_id, 11, MessageContextType::Vote, "{}").unwrap();
    backdate(
        &mut conn,
        "messagecontextstate",
        "last_updated_at",
        stale_msg.id,
        now() - Duration::hours(3),
    );

    contexts::prune_expired_callback_contexts(&mut conn).unwrap();
    contexts::prune_expired_message_contexts(&mut conn).unwrap();

    assert!(contexts::callback_get(&mut conn, user_id, -600, ChatContextType::Vote)
        .unwrap_err()
        .is_not_found());
    assert_eq!(
        contexts::callback_get(&mut conn, user_id, -601, ChatContextType::Vote).unwrap().id,
        fresh_cb.id,
    );
    assert!(contexts::message_get(&mut conn, user_id, 10, MessageContextType::Vote)
        .unwrap_err()
        .is_not_found());
    assert_eq!(
        contexts::message_get(&mut conn, user_id, 11, MessageContextType::Vote).unwrap().id,
        fresh_msg.id,
    );
}

// ===========================================================================
// transactions and error fidelity
// ===========================================================================

#[test]
fn atomic_rolls_back_and_preserves_error_variants() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 12_001);

    // Rollback: the poll inserted before the failure must not survive.
    let err = atomic(&mut conn, |tx| {
        poll_with(tx, creator, false);
        Err::<(), _>(DbError::NotFound)
    })
    .unwrap_err();
    assert!(err.is_not_found(), "atomic must not rewrite our own error");
    assert_eq!(polls::count_polls_created(&mut conn, creator).unwrap(), 0);

    // Success path commits.
    let id = atomic(&mut conn, |tx| Ok(poll_with(tx, creator, false))).unwrap();
    assert_eq!(polls::count_polls_created(&mut conn, creator).unwrap(), 1);
    assert!(polls::get(&mut conn, id).is_ok());
}

#[test]
fn foreign_key_violations_propagate_instead_of_looking_like_not_found() {
    let (_g, mut conn) = acquire();

    // No such poll: the FK to `polls` rejects this insert.
    let err = vote_rows::voters_batch_insert(&mut conn, 987_654, &[1]).unwrap_err();
    assert!(!err.is_not_found(), "an FK violation must not be reported as NotFound");
    assert!(
        matches!(err, DbError::Database(_)),
        "expected DbError::Database, got {err:?}",
    );

    // And a duplicate on a plain (non-ignore) batch insert is an error too.
    let creator = user_with(&mut conn, 12_101);
    let poll_id = poll_with(&mut conn, creator, false);
    whitelists::batch_insert(&mut conn, &[NewChatWhitelist::new(poll_id, 1)]).unwrap();
    let err = whitelists::batch_insert(&mut conn, &[NewChatWhitelist::new(poll_id, 1)]).unwrap_err();
    assert!(!err.is_not_found());
}

#[test]
fn utf8mb4_content_round_trips() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 13_001);

    let title = "Pizza 🍕 or 🍣 sushi? — ünïcødé";
    let mut new = NewPoll::new(title, creator, ts(0), ts(1));
    new.open_registration = true;
    let poll = polls::create(&mut conn, &new).unwrap();
    vote_rows::options_batch_insert(
        &mut conn,
        &[NewPollOption::new(poll.id, "🍕 pineapple", 1)],
    )
    .unwrap();

    assert_eq!(polls::get(&mut conn, poll.id).unwrap().desc, title);
    assert_eq!(
        vote_rows::options_for_poll(&mut conn, poll.id).unwrap()[0].option_name,
        "🍕 pineapple",
    );

    // Usernames live in a 255-char utf8mb4 column.
    users::upsert_username(&mut conn, 13_002, "ünïcødé_ñame").unwrap();
    assert_eq!(
        users::select_by_username(&mut conn, "ünïcødé_ñame").unwrap().len(),
        1,
    );
}

// ===========================================================================
// connection pooling (r2d2)
// ===========================================================================

/// Server-side thread id of a connection — lets a test tell a reused
/// connection from a freshly opened one.
fn connection_id(conn: &mut diesel::mysql::MysqlConnection) -> i64 {
    #[derive(diesel::QueryableByName)]
    struct Id {
        #[diesel(sql_type = diesel::sql_types::BigInt)]
        id: i64,
    }
    let row: Id = diesel::sql_query("SELECT CONNECTION_ID() AS id")
        .get_result(conn)
        .expect("CONNECTION_ID()");
    row.id
}

fn ping(conn: &mut diesel::mysql::MysqlConnection) -> std::result::Result<(), diesel::result::Error> {
    diesel::sql_query("SELECT 1").execute(conn).map(|_| ())
}

#[test]
fn pool_reuses_idle_connections_and_replaces_killed_ones() {
    let (_g, conn) = acquire();
    drop(conn);

    let pool = pool::pool_url_with(
        &support::test_url(),
        &pool::PoolConfig {
            max_size: 2,
            ..Default::default()
        },
    )
    .expect("build pool");

    // A returned connection is reused, not thrown away.
    let victim_id = {
        let mut a = pool::get(&pool).unwrap();
        connection_id(&mut a)
    };
    {
        let mut b = pool::get(&pool).unwrap();
        assert_eq!(
            connection_id(&mut b),
            victim_id,
            "an idle connection should be handed back out",
        );
    }

    // Kill a checked-in connection from the server side, exactly what
    // MariaDB's `wait_timeout` does to a long-idle client. The pool must not
    // hand the corpse out: `test_on_check_out` pings and opens a replacement.
    let mut victim = pool::get(&pool).unwrap();
    assert_eq!(connection_id(&mut victim), victim_id);
    {
        let mut killer = pool::get(&pool).unwrap();
        assert_ne!(connection_id(&mut killer), victim_id, "pool must grow past the held conn");
        diesel::sql_query(format!("KILL CONNECTION {victim_id}"))
            .execute(&mut killer)
            .expect("KILL CONNECTION");
    }
    // The victim is dead now, so a bare connection would fail here — this is
    // the failure the pool exists to hide.
    assert!(ping(&mut victim).is_err(), "killed connection should be unusable");
    drop(victim);

    let mut fresh = pool::get(&pool).unwrap();
    ping(&mut fresh).expect("pool must transparently replace a killed connection");
    assert_ne!(
        connection_id(&mut fresh),
        victim_id,
        "the dead connection must have been replaced, not reused",
    );
}

#[test]
fn pool_fails_at_build_time_when_the_server_is_unreachable() {
    // Port 1 never has a MariaDB behind it, so `Pool::build` (which opens one
    // connection eagerly) must fail here rather than on the first query.
    // `build` retries until `connection_timeout`, hence the short timeout.
    let cfg = pool::PoolConfig {
        connection_timeout: std::time::Duration::from_millis(300),
        ..Default::default()
    };
    match pool::pool_url_with("mysql://rcv:rcv@127.0.0.1:1/rcv_test", &cfg) {
        Err(DbError::Pool(_)) => {}
        Err(other) => panic!("unexpected error kind: {other:?}"),
        Ok(_) => panic!("pool built against an unreachable server"),
    }
}

#[test]
fn pool_times_out_when_exhausted() {
    let (_g, conn) = acquire();
    drop(conn);

    let pool = pool::pool_url_with(
        &support::test_url(),
        &pool::PoolConfig {
            max_size: 1,
            connection_timeout: std::time::Duration::from_millis(250),
            ..Default::default()
        },
    )
    .expect("build pool");

    let _held = pool::get(&pool).unwrap();
    match pool::get(&pool) {
        Err(DbError::Pool(e)) => {
            assert!(
                e.to_string().contains("timed out"),
                "unexpected pool error text: {e}",
            );
        }
        Err(other) => panic!("an exhausted pool must report a pool error, got {other:?}"),
        Ok(_) => panic!("a pool of max_size 1 handed out a second connection"),
    }
}

#[test]
fn pooled_connection_works_with_the_crate_functions() {
    let (_g, conn) = acquire();
    drop(conn);

    let pool = pool::pool_url(&support::test_url()).expect("build pool");

    // `&mut conn` coerces to `&mut MysqlConnection` for the free functions...
    let mut conn = pool::get(&pool).unwrap();
    let (user, created) = users::get_or_create_by_tele_id(&mut conn, 9_900_777, None).unwrap();
    assert!(created);
    let (same, created) = users::get_or_create_by_tele_id(&mut conn, 9_900_777, None).unwrap();
    assert!(!created);
    assert_eq!(same.id, user.id);

    // ...and `atomic` accepts a pooled connection directly.
    let poll_id = atomic(&mut conn, |tx| {
        Ok(polls::create(tx, &NewPoll::new("Pooled?", user.id, ts(0), ts(3)))?.id)
    })
    .unwrap();
    assert_eq!(polls::get(&mut conn, poll_id).unwrap().creator_id, user.id);
}

#[test]
fn voters_with_users_left_joins_and_survives_a_deleted_account() {
    let (_g, mut conn) = acquire();
    let creator = user_with(&mut conn, 9_901_700);
    let poll_id = poll_with(&mut conn, creator, true);

    let keeper = user_with(&mut conn, 9_901_701);
    let (kept, _) = vote_rows::poll_voter_get_or_create(&mut conn, poll_id, keeper).unwrap();
    let gone = user_with(&mut conn, 9_901_702);
    vote_rows::poll_voter_get_or_create(&mut conn, poll_id, gone).unwrap();

    // closing + deleting the account nulls `user_id` instead of removing the row
    let doomed = users::get_by_tele_id(&mut conn, 9_901_702).unwrap();
    users::delete_account(&mut conn, &doomed).unwrap();

    let rows = vote_rows::voters_with_users_for_poll(&mut conn, poll_id).unwrap();
    assert_eq!(rows.len(), 2, "the closed-poll registration must be kept");
    assert_eq!(rows[0].voter.id, kept.id);
    assert_eq!(
        rows[0].user.as_ref().map(|u| u.tele_id),
        Some(9_901_701),
        "the live account is joined in"
    );
    assert_eq!(rows[1].voter.user_id, None, "unlinked, not deleted");
    assert!(rows[1].user.is_none(), "LEFT JOIN must not drop the row");
}
