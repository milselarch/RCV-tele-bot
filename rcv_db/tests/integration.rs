//! Integration tests against a real MariaDB/MySQL instance.
//!
//! Skipped (not failed) unless `DATABASE_URL` is set, e.g.
//! `mysql://rcv:rcv@localhost/rcv_test`. Tables created by
//! `connect`'s init path / `rcv_db::connection::create_tables` are
//! assumed to match `rcv_bot/migrations/001_migrations.py`.

use diesel::mysql::MysqlConnection;
use rcv_db::models::*;
use rcv_db::types::{ChatContextType, MessageContextType};

fn test_env() -> Option<MysqlConnection> {
    let url = std::env::var("DATABASE_URL").ok()?;
    let mut conn = rcv_db::connection::connect_url(&url).unwrap();
    // make tables exist (idempotent)
    rcv_db::connection::create_tables(&mut conn).unwrap();
    Some(conn)
}

const TELE_A: i64 = 9_900_000_1;
const TELE_B: i64 = 9_900_000_2;

/// (re)create a deterministic test user; callers must hold an open conn
fn ensure_user(conn: &mut MysqlConnection, tele: i64) -> User {
    if let Ok(u) = rcv_db::users::get_by_tele_id(conn, tele) {
        let _ = rcv_db::users::delete_account(conn, &u);
    }
    rcv_db::users::batch_insert(
        conn,
        &[NewUser {
            tele_id: tele,
            username: Some("rcvtest".to_string()),
            credits: Some(42),
            subscription_tier: Some(1),
        }],
    )
    .unwrap();
    rcv_db::users::get_by_tele_id(conn, tele).unwrap()
}

#[test]
fn users_roundtrip_and_cascade_delete() {
    let mut conn = match test_env() {
        Some(c) => c,
        None => {
            eprintln!("skipping: no DATABASE_URL");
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
    let mut conn = match test_env() {
        Some(c) => c,
        None => {
            eprintln!("skipping: no DATABASE_URL");
            return;
        }
    };
    let creator = ensure_user(&mut conn, TELE_B);

    let now = rcv_db::connection::now();
    let poll = rcv_db::polls::create(
        &mut conn,
        &NewPoll {
            desc: "test poll".to_string(),
            close_time: None,
            open_time: now,
            closed: false,
            vote_algorithm: 0,
            open_registration: true,
            auto_refill: false,
            creator_id: creator.id,
            max_voters: 5,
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

    rcv_db::vote_rows::batch_insert(
        &mut conn,
        &[
            NewPollOption {
                poll_id: poll.id,
                option_name: "A".to_string(),
                option_number: 1,
            },
            NewPollOption {
                poll_id: poll.id,
                option_name: "B".to_string(),
                option_number: 2,
            },
        ],
    )
    .unwrap();
    let opts = rcv_db::vote_rows::options_for_poll(&mut conn, poll.id).unwrap();
    assert_eq!(opts.len(), 2);

    let (pv, created) = rcv_db::vote_rows::get_or_create(&mut conn, poll.id, creator.id).unwrap();
    assert!(created);
    rcv_db::vote_rows::insert_many(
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
    assert_eq!(rankings[0].1, Some(opts[0].id));
    assert_eq!(rankings[0].2, None);

    rcv_db::vote_rows::save_poll_winner(&mut conn, poll.id, opts[0].id).unwrap();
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
    let mut conn = match test_env() {
        Some(c) => c,
        None => {
            eprintln!("skipping: no DATABASE_URL");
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
    let mut conn = match test_env() {
        Some(c) => c,
        None => {
            eprintln!("skipping: no DATABASE_URL");
            return;
        }
    };
    let u = ensure_user(&mut conn, TELE_B);

    let poll = rcv_db::polls::create(
        &mut conn,
        &NewPoll {
            desc: "wl".to_string(),
            close_time: None,
            open_time: rcv_db::connection::now(),
            closed: false,
            vote_algorithm: 0,
            open_registration: true,
            auto_refill: false,
            creator_id: u.id,
            max_voters: 3,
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
        },
    )
    .unwrap();
    assert!(ticket.id > 0);
    assert_eq!(rcv_db::payments::get_support_ticket(&mut conn, ticket.id).unwrap().info, "test ticket");

    let pay = rcv_db::payments::create(
        &mut conn,
        &NewPayment {
            user_id: u.id,
            telegram_payment_charge_id: Some("charge_1".to_string()),
            amount: 100,
            invoice_payload: Some("{}".to_string()),
        },
    )
    .unwrap();
    assert!(!pay.paid);
    rcv_db::payments::update(
        &mut conn,
        pay.id,
        &PaymentUpdate {
            telegram_payment_charge_id: Some("charge_2".to_string()),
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
