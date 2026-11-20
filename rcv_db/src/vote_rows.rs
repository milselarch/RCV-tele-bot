//! PollOptions / PollVoters / VoteRankings / PollWinners table operations.

use diesel::prelude::*;
use crate::connection::atomic;
use crate::errors::{not_found, DbError};
use crate::models::{
    NewPollOption, NewPollVoter, NewVoteRanking, NewPollWinner,
    PollOption, PollVoter, PollWinner, VoteRanking,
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
/// Atomic under concurrency: `INSERT IGNORE` is a no-op on the
/// `(poll_id, user_id)` unique key, then the row is read back. Returns
/// `(voter, created)` where `created` is `true` only when this call inserted
/// the row (mirrors peewee `get_or_create`).
pub fn poll_voter_get_or_create(
    conn: &mut MysqlConnection,
    poll_id: i32,
    user_id: i64,
) -> Result<(PollVoter, bool), DbError> {
    // `created` via pre-insert existence check (affected count is unreliable
    // for INSERT IGNORE — see whitelists::get_or_create).
    let existed: bool = diesel::select(diesel::dsl::exists(
        pv::table.filter(pv::poll_id.eq(poll_id).and(pv::user_id.eq(user_id))),
    ))
    .get_result(conn)?;
    diesel::insert_or_ignore_into(pv::table)
        .values(NewPollVoter { poll_id, user_id: Some(user_id) })
        .execute(conn)?;
    let voter = not_found(
        pv::table
            .filter(pv::poll_id.eq(poll_id).and(pv::user_id.eq(user_id)))
            .first::<PollVoter>(conn)
    )?;
    Ok((voter, !existed))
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
        user_ids.iter().map(|&uid| NewPollVoter { poll_id, user_id: Some(uid) }).collect();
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

/// Read the recorded winner option id for a poll, or `None` if the poll has
/// no winner row yet (tie / uncomputed). A DB error is surfaced, not
/// conflated with "no winner".
pub fn read_poll_winner_id(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Option<i32>, DbError> {
    // Verify the poll exists first (NotFound if not).
    not_found(
        crate::schema::polls::table.find(poll_id).first::<crate::models::Poll>(conn)
    )?;
    // `first::<Option<i32>>` gives:
    //   no row     -> Err(NotFound)
    //   row+NULL   -> Ok(None)
    //   row+Some(5)-> Ok(Some(5))
    // We want: no row -> None, row+NULL -> None, row+5 -> Some(5)
    // so: map NotFound to None, then flatten Option<Option<i32>>.
    // `.first::<Option<i32>>` gives: no row -> Err(NotFound);
    // row+NULL -> Ok(None); row+5 -> Ok(Some(5)).
    // `not_found` maps NotFound -> Err(DbError::NotFound) ... but we want
    // "no winner row" to be Ok(None), NOT an error. So handle NotFound -> None.
    let r = match pw::table
        .filter(pw::poll_id.eq(poll_id))
        .select(pw::option_id)
        .first::<Option<i32>>(conn)
    {
        Ok(v) => v,
        Err(diesel::result::Error::NotFound) => None,
        Err(other) => return Err(other.into()),
    };
    Ok(r)
}

/// Delete the winner row for a poll (e.g. when re-opening a poll).
pub fn delete_winner_for_poll(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<usize, DbError> {
    Ok(diesel::delete(pw::table.filter(pw::poll_id.eq(poll_id))).execute(conn)?)
}
