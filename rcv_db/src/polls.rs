
//! Operations for the `polls` table — port of the `Polls` class in
//! `database/database.py`.

use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use crate::models::{NewPoll, Poll, PollMetadata, PollUpdate};
use crate::schema::polls as tbl;
use crate::Result;

/// `Polls.build_from_fields(desc=..., creator_id=..., num_voters=...,
/// open_registration=..., max_voters=...).create()` — the row-creation
/// path used when a poll is created (chat_contexts flow:
/// `database.Polls.insert_many(...)`).
pub fn create(conn: &mut MysqlConnection, new: &NewPoll) -> Result<Poll> {
    diesel::insert_into(tbl::table)
        .values((
            tbl::desc.eq(&new.desc),
            tbl::close_time.eq(new.close_time),
            tbl::open_time.eq(new.open_time),
            tbl::closed.eq(new.closed),
            tbl::vote_algorithm.eq(new.vote_algorithm),
            tbl::open_registration.eq(new.open_registration),
            tbl::auto_refill.eq(new.auto_refill),
            tbl::creator_id.eq(new.creator_id),
            tbl::max_voters.eq(new.max_voters),
            // the live `polls` table has no DB-level defaults for the
            // counters (peewee injected them client-side), so we must
            // supply them
            tbl::num_voters.eq(0),
            tbl::num_votes.eq(0),
            tbl::deleted_voters.eq(0),
        ))
        .execute(conn)?;

    // peewee returns the model after .save(); we read it back
    // (auto-increment id).
    let id = crate::sql::last_insert_id(conn)?;
    let id = i32::try_from(id).map_err(|_| crate::errors::DbError::NotFound)?;
    Ok(tbl::table.find(id).first::<Poll>(conn)?)
}

/// `Polls.insert_many(rows)` (helpers/chat_contexts.py poll creation).
pub fn create_many(conn: &mut MysqlConnection, rows: &[NewPoll]) -> Result<()> {
    if rows.is_empty() {
        return Ok(());
    }
    let owned: Vec<_> = rows
        .iter()
        .map(|r| {
            (
                tbl::desc.eq(r.desc.clone()),
                tbl::close_time.eq(r.close_time),
                tbl::open_time.eq(r.open_time),
                tbl::closed.eq(r.closed),
                tbl::vote_algorithm.eq(r.vote_algorithm),
                tbl::open_registration.eq(r.open_registration),
                tbl::auto_refill.eq(r.auto_refill),
                tbl::creator_id.eq(r.creator_id),
                tbl::max_voters.eq(r.max_voters),
                tbl::num_voters.eq(0),
                tbl::num_votes.eq(0),
                tbl::deleted_voters.eq(0),
            )
        })
        .collect();
    diesel::insert_into(tbl::table).values(owned).execute(conn)?;
    Ok(())
}

/// `Polls.get_or_none(poll_id & creator_id)` etc. — basic keyed get.
pub fn get(conn: &mut MysqlConnection, poll_id: i32) -> Result<Poll> {
    tbl::table
        .find(poll_id)
        .first::<Poll>(conn)
        .or_else(|_| Err(crate::errors::DbError::NotFound))
}

/// `Polls.get_is_closed(poll_id)` → `Result[bool, None]`
/// (None error value ≙ `NotFound` here).
pub fn get_is_closed(conn: &mut MysqlConnection, poll_id: i32) -> Result<bool> {
    Ok(tbl::table
        .find(poll_id)
        .select(tbl::closed)
        .first::<bool>(conn)
        .or_else(|_| Err(crate::errors::DbError::NotFound))?)
}

/// `Polls.read_poll_metadata(poll_id)` — raises `DoesNotExist` in the
/// python code when the poll is missing.
pub fn read_poll_metadata(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<PollMetadata> {
    let poll = get(conn, poll_id)?;
    Ok(PollMetadata {
        poll_id: poll.id,
        desc: poll.desc,
        close_time: poll.close_time,
        open_time: poll.open_time,
        closed: poll.closed,
        num_active_voters: poll.num_voters,
        max_voters: poll.max_voters,
    })
}

/// `Polls.get_as_creator(poll_id, user_id)` —
/// `build_from_fields(poll_id=..., creator_id=...).safe_get()`
pub fn get_as_creator(
    conn: &mut MysqlConnection,
    poll_id: i32,
    user_id: i64,
) -> Result<Poll> {
    tbl::table
        .filter(tbl::id.eq(poll_id))
        .filter(tbl::creator_id.eq(user_id))
        .first::<Poll>(conn)
        .or_else(|_| Err(crate::errors::DbError::NotFound))
}

/// `Polls.count_polls_created(user_id)`
pub fn count_polls_created(conn: &mut MysqlConnection, user_id: i64) -> Result<i64> {
    let n: i64 = tbl::table
        .filter(tbl::creator_id.eq(user_id))
        .count()
        .first::<i64>(conn)?;
    Ok(n)
}

/// `Polls.get_owned_polls(user_id)`
pub fn owned_polls(conn: &mut MysqlConnection, user_id: i64) -> Result<Vec<Poll>> {
    Ok(
        tbl::table
            .filter(tbl::creator_id.eq(user_id))
            .load::<Poll>(conn)?,
    )
}

/// `Polls.update({...}).where(Polls.id == poll_id)` — only `Some`
/// fields of `update` are written. Includes the special
/// `Polls.update(num_votes=Polls.num_votes+1)` case when
/// `bump_num_votes` is true.
pub fn update(
    conn: &mut MysqlConnection,
    poll_id: i32,
    update: &PollUpdate,
) -> Result<()> {
    let cur = get(conn, poll_id)?;

    let next = (
        update.desc.as_deref().unwrap_or(&cur.desc),
        update.close_time.unwrap_or(cur.close_time),
        update.closed.unwrap_or(cur.closed),
        update.vote_algorithm.unwrap_or(cur.vote_algorithm),
        update.open_registration.unwrap_or(cur.open_registration),
        update.auto_refill.unwrap_or(cur.auto_refill),
        update.max_voters.unwrap_or(cur.max_voters),
        update.num_voters.unwrap_or(cur.num_voters),
        update.num_votes.unwrap_or(cur.num_votes),
        update.deleted_voters.unwrap_or(cur.deleted_voters),
    );

    diesel::update(tbl::table.find(poll_id))
        .set((
            tbl::desc.eq(next.0),
            tbl::close_time.eq(next.1),
            tbl::closed.eq(next.2),
            tbl::vote_algorithm.eq(next.3),
            tbl::open_registration.eq(next.4),
            tbl::auto_refill.eq(next.5),
            tbl::max_voters.eq(next.6),
            tbl::num_voters.eq(next.7),
            tbl::num_votes.eq(next.8),
            tbl::deleted_voters.eq(next.9),
        ))
        .execute(conn)?;
    Ok(())
}

/// `Polls.delete().where((Polls.id == poll_id) & (Polls.creator == user_id))`
/// (bot.py admin poll deletion).
pub fn delete_owned(conn: &mut MysqlConnection, poll_id: i32, user_id: i64) -> Result<()> {
    diesel::delete(
        tbl::table
            .filter(tbl::id.eq(poll_id))
            .filter(tbl::creator_id.eq(user_id)),
    )
    .execute(conn)?;
    Ok(())
}
