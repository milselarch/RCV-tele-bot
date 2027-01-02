//! PollOptions / PollVoters / VoteRankings / PollWinners table operations.

use diesel::dsl::DuplicatedKeys;
use diesel::prelude::*;
use crate::connection::atomic;
use crate::errors::{not_found, DbError};
use crate::models::{
    NewPollOption, NewPollVoter, NewVoteRanking, NewPollWinner,
    Poll, PollOption, PollVoter, PollWinner, VoteRanking,
};
use crate::schema::polloptions as po;
use crate::schema::pollvoters as pv;
use crate::schema::voterankings as vr;
use crate::schema::pollwinners as pw;
use crate::schema::polls as p;

// --- PollOptions -----------------------------------------------------------

/// All options for a poll, in display order (`option_number`).
pub fn options_for_poll(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Vec<PollOption>, DbError> {
    Ok(po::table
        .filter(po::poll_id.eq(poll_id))
        .order(po::option_number.asc())
        .load::<PollOption>(conn)?)
}

/// Batch-insert options for a poll.
pub fn options_batch_insert(
    conn: &mut MysqlConnection,
    options: &[NewPollOption],
) -> Result<usize, DbError> {
    if options.is_empty() {
        return Ok(0);
    }
    Ok(diesel::insert_into(po::table).values(options).execute(conn)?)
}

/// Client-side mirror of the `CHECK (special_value < 0)` constraint and the
/// `option_id XOR special_value` invariant from the python source.
///
/// The database only enforces "special_value is negative"; that a row has
/// exactly one of the two is purely an application rule, so it is checked here
/// rather than relying on a constraint violation.
fn validate_rankings(rows: &[NewVoteRanking]) -> Result<(), DbError> {
    for r in rows {
        let has_opt = r.option_id.is_some();
        let has_spec = r.special_value.map(|s| s < 0).unwrap_or(false);
        if has_opt == has_spec {
            return Err(DbError::Internal(
                "vote ranking must set exactly one of option_id / special_value(<0)"
                    .into(),
            ));
        }
    }
    Ok(())
}

/// Fetch one option by id.
pub fn option_get(
    conn: &mut MysqlConnection,
    option_id: i32,
) -> Result<PollOption, DbError> {
    not_found(po::table.find(option_id).first::<PollOption>(conn))
}

// --- PollVoters ------------------------------------------------------------

/// Get-or-create the poll-voter registration for (poll, user).
///
/// Safe under concurrency: the insert uses
/// `ON DUPLICATE KEY UPDATE id = id` (a no-op on the `(poll_id, user_id)`
/// unique key) and the row is then read back, so both racing callers get the
/// same row. `ON DUPLICATE KEY` is preferred over `INSERT IGNORE`, which would
/// also swallow foreign-key violations and truncation errors.
///
/// Returns `(voter, created)` mirroring peewee `get_or_create`'s boolean flag.
/// The flag comes from a pre-insert existence check, so under a genuine race
/// both callers can report `created == true` — informational only.
pub fn poll_voter_get_or_create(
    conn: &mut MysqlConnection,
    poll_id: i32,
    user_id: i64,
) -> Result<(PollVoter, bool), DbError> {
    // `created` via pre-insert existence check; the driver's affected-row
    // count cannot distinguish "inserted" from "no-op conflict".
    let existed: bool = diesel::select(diesel::dsl::exists(
        pv::table.filter(pv::poll_id.eq(poll_id).and(pv::user_id.eq(user_id))),
    ))
    .get_result(conn)?;
    diesel::insert_into(pv::table)
        .values(NewPollVoter::new(poll_id, Some(user_id)))
        .on_conflict(DuplicatedKeys)
        .do_nothing()
        .execute(conn)?;
    let voter = not_found(
        pv::table
            .filter(pv::poll_id.eq(poll_id).and(pv::user_id.eq(user_id)))
            .first::<PollVoter>(conn)
    )?;
    Ok((voter, !existed))
}

/// Register a voter, honouring the poll's voter limit.
///
/// The whole `PollService.register_user_id` sequence in one transaction:
///
/// 1. read the poll ([`DbError::NotFound`] if it is gone),
/// 2. get-or-create the `(poll, user)` registration,
/// 3. if that registration is *new* and the poll is already at
///    `max_voters` (and the caller did not pass `ignore_voter_limit`), roll
///    everything back and return [`DbError::VoterLimitReached`] — the python
///    original rolled back its inner peewee transaction for the same reason,
/// 4. bump `polls.num_voters` for a new registration, unless it came from the
///    username whitelist (`from_whitelist`, which counts the voter at
///    whitelist time instead).
///
/// Returns `(voter, created)`. Like the python original, the limit check is
/// read-then-write, so two simultaneous registrations can both slip under the
/// limit; the caller's Redis poll lock is what serialises real traffic.
pub fn register_voter(
    conn: &mut MysqlConnection,
    poll_id: i32,
    user_id: i64,
    ignore_voter_limit: bool,
    from_whitelist: bool,
) -> Result<(PollVoter, bool), DbError> {
    atomic(conn, |tx| {
        let poll = not_found(p::table.find(poll_id).first::<Poll>(tx))?;
        let limit_reached =
            !ignore_voter_limit && poll.num_active_voters() >= poll.max_voters;
        let (voter, created) = poll_voter_get_or_create(tx, poll_id, user_id)?;
        if created && limit_reached {
            return Err(DbError::VoterLimitReached);
        }
        if created && !from_whitelist {
            diesel::update(p::table.find(poll_id))
                .set(p::num_voters.eq(p::num_voters + 1))
                .execute(tx)?;
        }
        Ok((voter, created))
    })
}

/// Fetch the poll-voter registration for (poll, user) if it exists.
pub fn poll_voter_get(
    conn: &mut MysqlConnection,
    poll_id: i32,
    user_id: i64,
) -> Result<Option<PollVoter>, DbError> {
    Ok(
        pv::table
            .filter(pv::poll_id.eq(poll_id).and(pv::user_id.eq(user_id)))
            .first::<PollVoter>(conn)
            .optional()?,
    )
}

/// All registered voters for a poll.
pub fn voters_for_poll(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Vec<PollVoter>, DbError> {
    Ok(pv::table
        .filter(pv::poll_id.eq(poll_id))
        .order(pv::id.asc())
        .load::<PollVoter>(conn)?)
}

/// Mark a voter as having cast a vote.
pub fn mark_voted(
    conn: &mut MysqlConnection,
    poll_voter_id: i32,
) -> Result<(), DbError> {
    diesel::update(pv::table.find(poll_voter_id))
        .set(pv::voted.eq(true))
        .execute(conn)?;
    Ok(())
}

/// Batch-register voters for a poll (duplicate `(poll_id, user_id)` keys
/// surface as an integrity error, matching the Python `insert_many`).
pub fn voters_batch_insert(
    conn: &mut MysqlConnection,
    poll_id: i32,
    user_ids: &[i64],
) -> Result<usize, DbError> {
    if user_ids.is_empty() {
        return Ok(0);
    }
    let rows: Vec<NewPollVoter> =
        user_ids.iter().map(|&uid| NewPollVoter::new(poll_id, Some(uid))).collect();
    Ok(diesel::insert_into(pv::table).values(rows).execute(conn)?)
}

// --- VoteRankings ----------------------------------------------------------

/// True if the (poll, user) registration already has `voted = true`.
/// Errors propagate (a DB failure is not the same as "no vote").
pub fn has_voted(
    conn: &mut MysqlConnection,
    poll_id: i32,
    user_id: i64,
) -> Result<bool, DbError> {
    let n = pv::table
        .filter(
            pv::poll_id.eq(poll_id)
                .and(pv::user_id.eq(user_id))
                .and(pv::voted.eq(true)),
        )
        .count()
        .get_result::<i64>(conn)?;
    Ok(n > 0)
}

/// Insert a full ranking set for one voter, validating the
/// exactly-one-of invariant per row.
pub fn insert_rankings(
    conn: &mut MysqlConnection,
    rows: &[NewVoteRanking],
) -> Result<usize, DbError> {
    validate_rankings(rows)?;
    if rows.is_empty() {
        return Ok(0);
    }
    Ok(diesel::insert_into(vr::table).values(rows).execute(conn)?)
}

/// Delete all rankings for a voter. Returns the number of rows deleted —
/// `0` signals a first-time vote (the caller then marks the voter and bumps
/// the poll's vote counter).
pub fn clear_rankings_for_poll_voter(
    conn: &mut MysqlConnection,
    poll_voter_id: i32,
) -> Result<usize, DbError> {
    Ok(diesel::delete(
        vr::table.filter(vr::poll_voter_id.eq(poll_voter_id)),
    )
    .execute(conn)?)
}

/// All rankings for a poll, ordered `(poll_voter_id, ranking)` so a
/// sequential consumer (the RCV tally) sees each voter's preference list
/// contiguous — required by `PyVotesCounter`'s per-voter flush protocol.
pub fn rankings_for_poll(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Vec<VoteRanking>, DbError> {
    Ok(vr::table
        .inner_join(pv::table)
        .filter(pv::poll_id.eq(poll_id))
        .order((pv::id.asc(), vr::ranking.asc()))
        .select((
            vr::id,
            vr::poll_voter_id,
            vr::option_id,
            vr::special_value,
            vr::ranking,
        ))
        .load::<VoteRanking>(conn)?)
}

/// Atomic vote cast: replace a voter's rankings, and on a first-time vote
/// mark the voter voted and bump the poll's vote counter. Mirrors
/// `register_vote` (the single transaction in Python).
///
/// Returns `true` if this was the voter's first cast (no prior rankings).
pub fn cast_vote(
    conn: &mut MysqlConnection,
    poll_id: i32,
    poll_voter_id: i32,
    new_rankings: &[NewVoteRanking],
) -> Result<bool, DbError> {
    // Reject an invalid ranking set *before* touching the database, so a bad
    // vote never leaves the previous rankings deleted.
    validate_rankings(new_rankings)?;
    atomic(conn, |tx| {
        let deleted = diesel::delete(
            vr::table.filter(vr::poll_voter_id.eq(poll_voter_id)),
        )
        .execute(tx)?;
        if !new_rankings.is_empty() {
            diesel::insert_into(vr::table).values(new_rankings).execute(tx)?;
        }
        if deleted == 0 {
            mark_voted(tx, poll_voter_id)?;
            diesel::update(p::table.find(poll_id))
                .set(p::num_votes.eq(p::num_votes + 1))
                .execute(tx)?;
        }
        Ok(deleted == 0)
    })
}


// --- PollWinners -----------------------------------------------------------

/// Record (or overwrite) the poll's winner.
///
/// `option_id` may be `None` for a tie / no-winner result. Mirrors Python
/// `get_or_create` keyed on `poll_id` alone: an existing winner row is
/// updated in place rather than duplicated.
///
/// Note: this uses a SELECT-then-INSERT/UPDATE pattern (same as the Python
/// original). The `pollwinners` table has no unique constraint on `poll_id`,
/// so concurrent unsynchronized calls could create duplicate rows. In
/// practice the caller holds a Redis lock before calling this function
/// (see `get_poll_winner` in the Python layer), making this a non-issue.
/// Record (or recompute) the winner for a poll.
///
/// Keyed on `poll_id` **only** — there is deliberately no unique index on
/// `pollwinners.poll_id` in production (python serialises this with a Redis
/// lock), so this function avoids ever creating a second row for a poll.
///
/// `option_id` is `None` for a tie / no-winner state, which stores SQL `NULL`
/// (distinct from "no winner computed yet", where no row exists at all).
///
/// One deliberate divergence from peewee: python's
/// `PollWinners.build_from_fields(...).get_or_create()` returns an existing row
/// *unchanged*, whereas this overwrites it with the supplied value, so
/// re-running the tally is idempotent instead of silently keeping a stale
/// result. Call [`delete_winner_for_poll`] first if you want strict
/// "create-only" semantics.
pub fn save_poll_winner(
    conn: &mut MysqlConnection,
    poll_id: i32,
    option_id: Option<i32>,
) -> Result<PollWinner, DbError> {
    let existing: Option<PollWinner> = pw::table
        .filter(pw::poll_id.eq(poll_id))
        .first::<PollWinner>(conn)
        .optional()?;

    match existing {
        Some(row) => {
            diesel::update(pw::table.find(row.id))
                .set(pw::option_id.eq(option_id))
                .execute(conn)?;
            Ok(PollWinner { id: row.id, poll_id, option_id })
        }
        None => {
            diesel::insert_into(pw::table)
                .values(NewPollWinner { poll_id, option_id })
                .execute(conn)?;
            let id = i32::try_from(crate::sql::last_insert_id(conn)?)
                .map_err(|e| DbError::Internal(e.to_string()))?;
            Ok(PollWinner { id, poll_id, option_id })
        }
    }
}

/// Read the recorded winner option id for a poll.
///
/// Three states, and callers depend on telling them apart
/// (`helpers/rcv_tally.get_poll_winner` uses the error as its cache-miss
/// signal, so a stored tie must **not** look like "not computed yet"):
///
/// | database state                | result       |
/// |-------------------------------|--------------|
/// | no `pollwinners` row          | `Err(NotFound)` — never tallied, compute |
/// | row with `option_id IS NULL`  | `Ok(None)` — tallied, ended in a tie |
/// | row with `option_id = 5`      | `Ok(Some(5))` |
///
/// A `poll_id` that does not exist cannot have a winner row, so it also
/// yields `Err(NotFound)` — same as the python original, which only queries
/// `pollwinners`. Every other diesel error is propagated, never conflated
/// with "no winner": a dropped connection must not be mistaken for a miss.
pub fn read_poll_winner_id(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Option<i32>, DbError> {
    let row: Option<PollWinner> = pw::table
        .filter(pw::poll_id.eq(poll_id))
        .first::<PollWinner>(conn)
        .optional()?;
    match row {
        Some(winner) => Ok(winner.option_id),
        None => Err(DbError::NotFound),
    }
}

/// Delete the winner row for a poll (e.g. when re-opening a poll).
pub fn delete_winner_for_poll(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<usize, DbError> {
    Ok(diesel::delete(pw::table.filter(pw::poll_id.eq(poll_id))).execute(conn)?)
}

// --- voters joined with their user accounts ---------------------------------

/// A poll registration joined with the telegram account behind it.
///
/// `user` is `None` when the account was deleted while the poll was closed
/// (`pollvoters.user_id` was nulled out, see `users::delete_account`).
#[derive(Debug, Clone, PartialEq)]
pub struct VoterWithUser {
    pub voter: PollVoter,
    pub user: Option<crate::models::User>,
}

/// Registrations for a poll together with their user accounts, in one
/// `LEFT JOIN` query (mirrors `bot.py`'s voter-list handler).
///
/// Ordering is by `pollvoters.id` so the display order is stable.
pub fn voters_with_users_for_poll(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Vec<VoterWithUser>, DbError> {
    use crate::schema::users as u;
    type Row = (
        i32, i32, Option<i64>, bool,
        Option<i64>, Option<i64>, Option<String>,
        Option<i32>, Option<i32>, Option<chrono::NaiveDateTime>,
    );

    let rows: Vec<Row> = pv::table
        .left_join(u::table)
        .filter(pv::poll_id.eq(poll_id))
        .order(pv::id.asc())
        .select((
            pv::id, pv::poll_id, pv::user_id, pv::voted,
            u::id.nullable(), u::tele_id.nullable(), u::username.nullable(),
            u::credits.nullable(), u::subscription_tier.nullable(),
            u::deleted_at.nullable(),
        ))
        .load(conn)?;

    Ok(rows
        .into_iter()
        .map(|(id, poll_id, user_id, voted, uid, tele_id, username, credits, tier, deleted_at)| {
            VoterWithUser {
                voter: PollVoter { id, poll_id, user_id, voted },
                user: match (uid, tele_id) {
                    (Some(id), Some(tele_id)) => Some(crate::models::User {
                        id,
                        tele_id,
                        username,
                        credits: credits.unwrap_or(0),
                        subscription_tier: tier.unwrap_or(0),
                        deleted_at,
                    }),
                    _ => None,
                },
            }
        })
        .collect())
}
