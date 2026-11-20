//! Integration tests against a real MariaDB/MySQL instance.
//!
//! Skipped (not failed) unless `RCV_DB_TEST_URL` or `DATABASE_URL` is set,
//! e.g. `mysql://rcv:rcv@localhost:3307/rcv_test`.
//! The tables are (re)created from `tests/production_schema.sql` — the live
//! production DDL — so these tests exercise the real column set/nullability/
//! indexes rather than the crate's own assumptions.

use diesel::mysql::MysqlConnection;
use diesel::RunQueryDsl;
use rcv_db::models::*;
use rcv_db::types::{ChatContextType, MessageContextType};

/// A fixed timestamp for NOT NULL datetime columns in tests.
fn ts() -> chrono::NaiveDateTime {
    chrono::DateTime::from_timestamp(1_700_000_000, 0).unwrap().naive_utc()
}

/// Refuse to run destructive tests against a non-test database.
fn assert_test_db(url: &str) {
    let lower = url.to_lowercase();
    assert!(
        lower.contains("rcv_test") || lower.contains("test"),
        "refusing to run destructive tests against a non-test database: {url}"
    );
}

/// The tests share a small set of well-known tele_ids, so they must run
/// one at a time against the single shared test database.
#[allow(dead_code)]
struct TestLock(std::sync::MutexGuard<'static, ()>);

static TEST_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

fn apply_fixture(url: &str) {
    let sql = std::fs::read_to_string("tests/production_schema.sql")
        .expect("tests/production_schema.sql missing (run from crate dir)");
    let mut buf = String::new();
    let mut stmts: Vec<String> = Vec::new();
    for line in sql.lines() {
        let t = line.trim();
        if t.is_empty() || t.starts_with("--") { continue; }
        buf.push_str(line);
        buf.push(' ');
        if t.ends_with(';') {
            stmts.push(buf.trim().trim_end_matches(';').to_string());
            buf.clear();
        }
    }
    if !buf.trim().is_empty() {
        stmts.push(buf.trim().trim_end_matches(';').to_string());
    }

    let mut conn = rcv_db::connection::connect_url(url).unwrap();
    for st in &stmts {
        diesel::sql_query(st)
            .execute(&mut conn)
            .unwrap_or_else(|e| panic!("fixture statement failed: {e}\n  SQL: {st}"));
    }
}

/// Connect, apply the production schema fixture, and hold the exclusive test
/// lock for the duration of the calling test.
fn test_env() -> Option<(MysqlConnection, TestLock)> {
    let url = std::env::var("RCV_DB_TEST_URL")
        .or_else(|_| std::env::var("DATABASE_URL"))
        .ok()?;
    assert_test_db(&url);

    let guard = TEST_LOCK
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    apply_fixture(&url);

    Some((rcv_db::connection::connect_url(&url).unwrap(), TestLock(guard)))
}

const TELE_A: i64 = 9_900_000_1;
const TELE_B: i64 = 9_900_000_2;

fn ensure_user(conn: &mut MysqlConnection, tele: i64) -> User {
    if let Ok(u) = rcv_db::users::get_by_tele_id(conn, tele) {
        let _ = rcv_db::users::delete_account(conn, &u);
    }
    rcv_db::users::batch_insert(
        conn,
        &[NewUser {
            tele_id: tele,
            username: Some("rcvtest".to_string()),
            credits: 42,
            subscription_tier: 1,
        }],
    )
    .unwrap();
    rcv_db::users::get_by_tele_id(conn, tele).unwrap()
}

#[test]
fn users_roundtrip_and_cascade_delete() {
    let (mut conn, _lock) = match test_env() {
        Some(c) => c,
        None => {
            eprintln!("skipping: no RCV_DB_TEST_URL");
            return;
        }
    };
    let u = ensure_user(&mut conn, TELE_A);

    assert_eq!(u.credits, 42);
    assert_eq!(u.username.as_deref(), Some("rcvtest"));

    rcv_db::users::update(
        &mut conn,
        u.id,
        &UserUpdate {
            username: Some(Some("rcvtest2".to_string())),
            credits: Some(7),
            subscription_tier: None,
            deleted_at: None,
        },
    )
    .unwrap();
    let u2 = rcv_db::users::get_by_tele_id(&mut conn, TELE_A).unwrap();
    assert_eq!(u2.credits, 7);
    assert_eq!(u2.username.as_deref(), Some("rcvtest2"));

    let _ = rcv_db::users::delete_account(&mut conn, &u2);
    assert!(matches!(
        rcv_db::users::get_by_tele_id(&mut conn, TELE_A),
        Err(rcv_db::DbError::NotFound)
    ));
}

#[test]
fn polls_options_voters_rankings_winner() {
    let (mut conn, _lock) = match test_env() {
        Some(c) => c,
        None => {
            eprintln!("skipping: no RCV_DB_TEST_URL");
            return;
        }
    };
    let creator = ensure_user(&mut conn, TELE_B);

    let poll = rcv_db::polls::create(
        &mut conn,
        &NewPoll {
            desc: "test poll".to_string(),
            close_time: ts(),
            open_time: rcv_db::connection::now(),
            closed: false,
            vote_algorithm: 0,
            open_registration: true,
            auto_refill: false,
            creator_id: creator.id,
            max_voters: 5,
            num_voters: 0,
            num_votes: 0,
            deleted_voters: 0,
        },
    )
    .unwrap();
    assert!(poll.id > 0);
    assert_eq!(
        rcv_db::polls::get_as_creator(&mut conn, poll.id, creator.id).unwrap().desc,
        "test poll"
    );
    assert!(!rcv_db::polls::get_is_closed(&mut conn, poll.id).unwrap());
    assert_eq!(
        rcv_db::polls::count_polls_created(&mut conn, creator.id).unwrap(),
        1
    );

    rcv_db::vote_rows::options_batch_insert(
        &mut conn,
        &[
            NewPollOption {
                id: None,
                poll_id: poll.id,
                option_name: "A".to_string(),
                option_number: 1,
            },
            NewPollOption {
                id: None,
                poll_id: poll.id,
                option_name: "B".to_string(),
                option_number: 2,
            },
        ],
    )
    .unwrap();
    let opts = rcv_db::vote_rows::options_for_poll(&mut conn, poll.id).unwrap();
    assert_eq!(opts.len(), 2);

    let (pv, created) = rcv_db::vote_rows::poll_voter_get_or_create(&mut conn, poll.id, creator.id).unwrap();
    assert!(created);
    rcv_db::vote_rows::insert_rankings(
        &mut conn,
        &[NewVoteRanking {
            poll_voter_id: pv.id,
            option_id: Some(opts[0].id),
            special_value: None,
            ranking: 1,
        }],
    )
    .unwrap();
    let rankings = rcv_db::vote_rows::rankings_for_poll(&mut conn, poll.id).unwrap();
    assert_eq!(rankings.len(), 1);
    assert_eq!(rankings[0].option_id, Some(opts[0].id));
    assert_eq!(rankings[0].special_value, None);

    rcv_db::vote_rows::save_poll_winner(&mut conn, poll.id, Some(opts[0].id)).unwrap();
    assert_eq!(
        rcv_db::vote_rows::read_poll_winner_id(&mut conn, poll.id).unwrap(),
        Some(opts[0].id)
    );

    rcv_db::users::delete_account(&mut conn, &creator).unwrap();
    assert!(rcv_db::polls::get(&mut conn, poll.id).is_err());
    assert_eq!(rcv_db::vote_rows::options_for_poll(&mut conn, poll.id).unwrap().len(), 0);
}

#[test]
fn contexts_save_state() {
    let (mut conn, _lock) = match test_env() {
        Some(c) => c,
        None => {
            eprintln!("skipping: no RCV_DB_TEST_URL");
            return;
        }
    };
    let u = ensure_user(&mut conn, TELE_A);

    let chat: i64 = 123;
    let row = rcv_db::contexts::callback_save_state(&mut conn, u.id, chat, ChatContextType::Vote, r#"{"step":1}"#).unwrap();
    assert_eq!(row.state, r#"{"step":1}"#);
    let row2 = rcv_db::contexts::callback_save_state(&mut conn, u.id, chat, ChatContextType::Vote, r#"{"step":2}"#).unwrap();
    assert_eq!(row2.state, r#"{"step":2}"#);
    let got = rcv_db::contexts::callback_get(&mut conn, u.id, chat, ChatContextType::Vote).unwrap();
    assert_eq!(got.state, r#"{"step":2}"#);

    let mrow = rcv_db::contexts::message_save_state(&mut conn, u.id, 777, MessageContextType::Vote, r#"{"m":1}"#).unwrap();
    assert_eq!(mrow.state, r#"{"m":1}"#);

    rcv_db::contexts::prune_expired_callback_contexts(&mut conn).unwrap();
    rcv_db::contexts::prune_expired_message_contexts(&mut conn).unwrap();

    let _ = rcv_db::users::delete_account(&mut conn, &u);
}

#[test]
fn whitelists_support_payments() {
    let (mut conn, _lock) = match test_env() {
        Some(c) => c,
        None => {
            eprintln!("skipping: no RCV_DB_TEST_URL");
            return;
        }
    };
    let u = ensure_user(&mut conn, TELE_B);

    let poll = rcv_db::polls::create(
        &mut conn,
        &NewPoll {
            desc: "wl".to_string(),
            close_time: ts(),
            open_time: rcv_db::connection::now(),
            closed: false,
            vote_algorithm: 0,
            open_registration: true,
            auto_refill: false,
            creator_id: u.id,
            max_voters: 3,
            num_voters: 0,
            num_votes: 0,
            deleted_voters: 0,
        },
    )
    .unwrap();

    let (cw, created) = rcv_db::whitelists::get_or_create(&mut conn, poll.id, 555).unwrap();
    assert!(created);
    let (cw2, created2) = rcv_db::whitelists::get_or_create(&mut conn, poll.id, 555).unwrap();
    assert!(!created2);
    assert_eq!(cw.id, cw2.id);
    assert!(rcv_db::whitelists::is_whitelisted(&mut conn, poll.id, 555).unwrap());
    assert!(!rcv_db::whitelists::is_whitelisted(&mut conn, poll.id, 556).unwrap());

    rcv_db::whitelists::usernamewhitelist_batch_insert(
        &mut conn,
        &[NewUsernameWhitelist {
            username: "alice".to_string(),
            poll_id: poll.id,
            user_id: Some(u.id),
        }],
    )
    .unwrap();
    let names = rcv_db::whitelists::usernames_for_poll(&mut conn, poll.id).unwrap();
    assert!(names.iter().any(|n| n == "alice"));

    let ticket = rcv_db::payments::create_support_ticket(
        &mut conn,
        &NewSupportTicket {
            info: "test ticket".to_string(),
            is_payment_support: true,
            resolved: false,
        },
    )
    .unwrap();
    assert!(ticket.id > 0);
    assert_eq!(rcv_db::payments::get_support_ticket(&mut conn, ticket.id).unwrap().info, "test ticket");

    let pay = rcv_db::payments::create(
        &mut conn,
        &NewPayment {
            user_id: u.id,
            telegram_payment_charge_id: "charge_1".to_string(),
            amount: 100,
            invoice_payload: "{}".to_string(),
        },
    )
    .unwrap();
    assert!(!pay.paid);
    rcv_db::payments::update(
        &mut conn,
        pay.id,
        &PaymentUpdate {
            telegram_payment_charge_id: Some("charge_2".to_string()),
            amount: None,
            paid: Some(true),
            processed: Some(true),
            invoice_payload: None,
            refunded_at: None,
            refund_amount: Some(0),
        },
    )
    .unwrap();
    let pay2 = rcv_db::payments::get(&mut conn, pay.id).unwrap();
    assert!(pay2.paid && pay2.processed);
    assert_eq!(pay2.telegram_payment_charge_id, "charge_2");

    let _ = rcv_db::users::delete_account(&mut conn, &u);
}
