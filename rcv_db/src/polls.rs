//! Polls table operations (mirrors `PollsProxy`).

use diesel::prelude::*;
use crate::errors::{not_found, DbError};
use crate::models::{NewPoll, Poll, PollMetadata, PollUpdate};
use crate::schema::polls as p;
use crate::sql::last_insert_id;

/// Create a poll and return the full row.
pub fn create(
    conn: &mut MysqlConnection,
    poll: &NewPoll,
) -> Result<Poll, DbError> {
    diesel::insert_into(p::table).values(poll).execute(conn)?;
    let id = i32::try_from(last_insert_id(conn)?).map_err(|e| DbError::Internal(e.to_string()))?;
    not_found(p::table.find(id).first::<Poll>(conn))
}

/// Batch-create polls (e.g. restoring from a snapshot).
pub fn create_many(
    conn: &mut MysqlConnection,
    polls: &[NewPoll],
) -> Result<usize, DbError> {
    Ok(diesel::insert_into(p::table).values(polls).execute(conn)?)
}

/// Fetch a poll by id.
pub fn get(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Poll, DbError> {
    not_found(p::table.find(poll_id).first::<Poll>(conn))
}

/// Just the `closed` flag.
pub fn get_is_closed(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<bool, DbError> {
    not_found(p::table.find(poll_id).select(p::closed).first::<bool>(conn))
}

/// The poll, filtered to be owned by a given user (returns `NotFound` otherwise).
pub fn get_as_creator(
    conn: &mut MysqlConnection,
    poll_id: i32,
    user_id: i64,
) -> Result<Poll, DbError> {
    not_found(
        p::table
            .filter(p::id.eq(poll_id).and(p::creator_id.eq(user_id)))
            .first::<Poll>(conn)
    )
}

/// Read-only poll summary.
///
/// `num_active_voters` is `num_voters - deleted_voters` (mirrors
/// `Polls.num_active_voters`), unlike the raw `num_voters` counter.
pub fn read_poll_metadata(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<PollMetadata, DbError> {
    let poll = get(conn, poll_id)?;
    Ok(PollMetadata {
        num_active_voters: poll.num_active_voters(),
        num_voters: poll.num_voters,
        num_deleted: poll.deleted_voters,
        num_votes: poll.num_votes,
        id: poll.id,
        question: poll.desc,
        max_voters: poll.max_voters,
        open_registration: poll.open_registration,
        closed: poll.closed,
        close_time: poll.close_time,
        open_time: poll.open_time,
    })
}

/// List all polls created by a user.
pub fn owned_polls(
    conn: &mut MysqlConnection,
    user_id: i64,
) -> Result<Vec<Poll>, DbError> {
    Ok(p::table
        .filter(p::creator_id.eq(user_id))
        .order(p::id.desc())
        .load::<Poll>(conn)?)
}

/// Count polls created by a user (for the subscription-tier limit).
pub fn count_polls_created(
    conn: &mut MysqlConnection,
    user_id: i64,
) -> Result<i64, DbError> {
    Ok(p::table
        .filter(p::creator_id.eq(user_id))
        .count()
        .get_result::<i64>(conn)?)
}

/// Atomic partial update (no prior read): `None` fields are skipped.
pub fn update(
    conn: &mut MysqlConnection,
    poll_id: i32,
    update: &PollUpdate,
) -> Result<Poll, DbError> {
    // See `users::update`: diesel refuses to build a statement with no SET
    // clause, so an empty changeset is answered as a read.
    if *update == PollUpdate::default() {
        return Ok(not_found(p::table.find(poll_id).first::<Poll>(conn))?);
    }
    // diesel connects with CLIENT_FOUND_ROWS (`mysql/connection/url.rs`), so
    // this is *matched* rows: 0 means "no such row", not "no column changed".
    let n = diesel::update(p::table.find(poll_id)).set(update).execute(conn)?;
    if n == 0 {
        return Err(DbError::NotFound);
    }
    Ok(not_found(p::table.find(poll_id).first::<Poll>(conn))?)
}

/// Flip only `polls.closed`. Mirrors `Polls.set_closed`.
///
/// Note: this does **not** clear the recorded winner. The bot's
/// `_set_poll_status` handler always deletes the `pollwinners` row and flips
/// `closed` together, in one transaction — use [`set_poll_status`] for that.
pub fn set_closed(
    conn: &mut MysqlConnection,
    poll_id: i32,
    closed: bool,
) -> Result<Poll, DbError> {
    update(conn, poll_id, &PollUpdate { closed: Some(closed), ..Default::default() })
}

/// Close (or reopen) a poll **and** discard its recorded winner, atomically.
///
/// This is the faithful port of the admin `_set_poll_status` handler
/// (`bot.py`), which wraps
///
/// ```text
/// PollWinners.delete().where(poll == poll_id).execute()
/// Polls.update(closed=closed).where(id == poll_id).execute()
/// ```
///
/// in a single `db.atomic()` block. Reopening a poll must invalidate the old
/// winner, otherwise `read_poll_winner_id` would keep serving a stale result.
///
/// Returns the updated poll, or [`DbError::NotFound`] if no such poll exists.
pub fn set_poll_status(
    conn: &mut MysqlConnection,
    poll_id: i32,
    closed: bool,
) -> Result<Poll, DbError> {
    crate::connection::atomic(conn, |tx| {
        diesel::delete(
            crate::schema::pollwinners::table
                .filter(crate::schema::pollwinners::poll_id.eq(poll_id)),
        )
        .execute(tx)?;
        update(tx, poll_id, &PollUpdate { closed: Some(closed), ..Default::default() })
    })
}

/// Atomically increment the poll's active-voter counter.
/// Mirrors `Polls.update({num_voters: num_voters + 1})`.
pub fn bump_num_voters(conn: &mut MysqlConnection, poll_id: i32) -> Result<(), DbError> {
    diesel::update(p::table.find(poll_id))
        .set(p::num_voters.eq(p::num_voters + 1))
        .execute(conn)?;
    Ok(())
}

/// Atomically increment the poll's cast-vote counter.
/// Mirrors `Polls.update({num_votes: num_votes + 1})`.
pub fn bump_num_votes(conn: &mut MysqlConnection, poll_id: i32) -> Result<(), DbError> {
    diesel::update(p::table.find(poll_id))
        .set(p::num_votes.eq(p::num_votes + 1))
        .execute(conn)?;
    Ok(())
}

/// Atomically increment the poll's deleted-voter counter.
pub fn bump_deleted_voters(conn: &mut MysqlConnection, poll_id: i32) -> Result<(), DbError> {
    diesel::update(p::table.find(poll_id))
        .set(p::deleted_voters.eq(p::deleted_voters + 1))
        .execute(conn)?;
    Ok(())
}

/// Delete a poll only if owned by the given creator (ownership guard).
pub fn delete_owned(
    conn: &mut MysqlConnection,
    poll_id: i32,
    creator_id: i64,
) -> Result<usize, DbError> {
    Ok(diesel::delete(
        p::table.filter(p::id.eq(poll_id).and(p::creator_id.eq(creator_id)))
    )
    .execute(conn)?)
}


/// Delete a poll row by id, **without** an ownership check.
///
/// This is the admin path (`bot.py`'s `/delete_poll`). Child rows cascade via
/// the FKs. Callers must authorise separately; ownership-scoped deletion is
/// [`delete_owned`].
pub fn delete(conn: &mut MysqlConnection, poll_id: i32) -> Result<usize, DbError> {
    Ok(diesel::delete(p::table.filter(p::id.eq(poll_id))).execute(conn)?)
}
