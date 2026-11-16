
//! `polloptions`, `pollvoters`, `voterrankings` and `pollwinners`
//! tables — port of the corresponding classes in
//! `database/database.py`.

use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use crate::models::{NewPollOption, NewPollVoter, NewVoteRanking, PollOption, PollVoter, PollWinner};
use crate::schema::{
    polloptions as opt_tbl, pollvoters as pv_tbl, pollwinners as pw_tbl,
    voterrankings as vr_tbl,
};
use crate::Result;

// -------------------------------------------------------------- polloptions --

/// `PollOptions.select().where(poll == poll_id)
/// .order_by(option_number)` (bot.py tally setup).
pub fn options_for_poll(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Vec<PollOption>> {
    Ok(opt_tbl::table
        .filter(opt_tbl::poll_id.eq(poll_id))
        .order(opt_tbl::option_number.asc())
        .load::<PollOption>(conn)?)
}

/// `PollOptions.select().where(option_id == X).first()`
/// (tele_helpers winning-option lookup).
pub fn get(conn: &mut MysqlConnection, option_id: i32) -> Result<PollOption> {
    opt_tbl::table
        .find(option_id)
        .first::<PollOption>(conn)
        .or_else(|_| Err(crate::errors::DbError::NotFound))
}

/// `PollOptions.batch_insert(rows)` (helpers/chat_contexts.py).
pub fn batch_insert(
    conn: &mut MysqlConnection,
    rows: &[NewPollOption],
) -> Result<()> {
    if rows.is_empty() {
        return Ok(());
    }
    let owned: Vec<_> = rows
        .iter()
        .map(|r| {
            (
                opt_tbl::poll_id.eq(r.poll_id),
                opt_tbl::option_name.eq(r.option_name.clone()),
                opt_tbl::option_number.eq(r.option_number),
            )
        })
        .collect();
    diesel::insert_into(opt_tbl::table)
        .values(owned)
        .execute(conn)?;
    Ok(())
}

// --------------------------------------------------------------- pollvoters --

/// `PollVoters.build_from_fields(poll_id=..., user_id=...)
/// .get_or_create()` — voter registration
/// (poll_service `register_for_poll` + `chat_contexts`).
///
/// Returns `(poll_voter, created)`.
pub fn get_or_create(
    conn: &mut MysqlConnection,
    poll_id: i32,
    user_id: i64,
) -> Result<(PollVoter, bool)> {
    let existing = pv_tbl::table
        .filter(pv_tbl::poll_id.eq(poll_id))
        .filter(pv_tbl::user_id.eq(Some(user_id)))
        .first::<PollVoter>(conn);
    match existing {
        Ok(row) => Ok((row, false)),
        Err(diesel::result::Error::NotFound) => {
            diesel::insert_into(pv_tbl::table)
                .values((
                    pv_tbl::poll_id.eq(poll_id),
                    pv_tbl::user_id.eq::<Option<i64>>(Some(user_id)),
                    pv_tbl::voted.eq(false),
                ))
                .execute(conn)?;
            let row = pv_tbl::table
                .filter(pv_tbl::poll_id.eq(poll_id))
                .filter(pv_tbl::user_id.eq(Some(user_id)))
                .first::<PollVoter>(conn)?;
            Ok((row, true))
        }
        Err(e) => Err(e.into()),
    }
}

/// `PollVoters.rows.batch_insert(rows)` (helpers/chat_contexts.py poll
/// creation flow).
pub fn voters_batch_insert(conn: &mut MysqlConnection, rows: &[NewPollVoter]) -> Result<()> {
    if rows.is_empty() {
        return Ok(());
    }
    let owned: Vec<_> = rows
        .iter()
        .map(|r| {
            (
                pv_tbl::poll_id.eq(r.poll_id),
                pv_tbl::user_id.eq(r.user_id),
                pv_tbl::voted.eq(false),
            )
        })
        .collect();
    diesel::insert_into(pv_tbl::table)
        .values(owned)
        .execute(conn)?;
    Ok(())
}

/// `PollVoters.rows.select().where(poll == poll_id)`
pub fn voters_for_poll(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Vec<PollVoter>> {
    Ok(pv_tbl::table
        .filter(pv_tbl::poll_id.eq(poll_id))
        .load::<PollVoter>(conn)?)
}

/// `PollVoters.build_from_fields(user_id=..., poll_id=..., voted=True)
/// .safe_get()` (`check_has_voted`)
pub fn has_voted(conn: &mut MysqlConnection, poll_id: i32, user_id: i64) -> bool {
    pv_tbl::table
        .filter(pv_tbl::poll_id.eq(poll_id))
        .filter(pv_tbl::user_id.eq(Some(user_id)))
        .filter(pv_tbl::voted.eq(true))
        .first::<PollVoter>(conn)
        .is_ok()
}

/// `PollVoters.update(voted=True).where(id == poll_voter_id)`
pub fn mark_voted(conn: &mut MysqlConnection, poll_voter_id: i32) -> Result<()> {
    diesel::update(pv_tbl::table.find(poll_voter_id))
        .set(pv_tbl::voted.eq(true))
        .execute(conn)?;
    Ok(())
}

/// `PollVoters.get_or_none(poll_id & user_id)`
pub fn get_poll_voter(
    conn: &mut MysqlConnection,
    poll_id: i32,
    user_id: i64,
) -> Result<Option<PollVoter>> {
    Ok(pv_tbl::table
        .filter(pv_tbl::poll_id.eq(poll_id))
        .filter(pv_tbl::user_id.eq(Some(user_id)))
        .first::<PollVoter>(conn)
        .optional()?)
}

// ------------------------------------------------------------- voterrankings --

/// `VoteRankings.insert_many(vote_rankings)` (poll_service vote flow).
pub fn insert_many(
    conn: &mut MysqlConnection,
    rows: &[NewVoteRanking],
) -> Result<()> {
    validate(rows)?;
    if rows.is_empty() {
        return Ok(());
    }
    let owned: Vec<_> = rows
        .iter()
        .map(|r| {
            (
                vr_tbl::poll_voter_id.eq(r.poll_voter_id),
                vr_tbl::option_id.eq(r.option_id),
                vr_tbl::special_value.eq(r.special_value),
                vr_tbl::ranking.eq(r.ranking),
            )
        })
        .collect();
    diesel::insert_into(vr_tbl::table)
        .values(owned)
        .execute(conn)?;
    Ok(())
}

/// Schema-level invariant: each row must have exactly one of
/// `option_id` / `special_value (< 0)` (peewee CHECK + code asserts).
fn validate(rows: &[NewVoteRanking]) -> Result<()> {
    for r in rows {
        let has_option = r.option_id.is_some();
        let has_special = r.special_value.map(|v| v < 0).unwrap_or(false);
        if has_option == has_special {
            return Err(crate::errors::DbError::Integrity(
                "vote ranking must have exactly one of option_id / special_value(<0)"
                    .to_string(),
            ));
        }
    }
    Ok(())
}

/// `VoteRankings.select().join(PollVoters, ...).where(poll_id = X)
/// .order_by(option, ranking)` (bot.py tally vote-read path).
pub fn rankings_for_poll(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Vec<(i32, Option<i32>, Option<i32>, i32)>> {
    Ok(vr_tbl::table
        .inner_join(pv_tbl::table.on(pv_tbl::id.eq(vr_tbl::poll_voter_id)))
        .filter(pv_tbl::poll_id.eq(poll_id))
        .select((
            vr_tbl::poll_voter_id,
            vr_tbl::option_id,
            vr_tbl::special_value,
            vr_tbl::ranking,
        ))
        .order((vr_tbl::option_id.asc(), vr_tbl::ranking.asc()))
        .load::<(i32, Option<i32>, Option<i32>, i32)>(conn)?)
}

/// `VoteRankings.delete().where(poll_voter == poll_voter_id)` —
/// "clear the user's previous vote" (poll_service).
/// Returns the number of rows deleted
/// (`is_first_vote = num_rows_deleted == 0` in the python code).
pub fn clear_for_poll_voter(
    conn: &mut MysqlConnection,
    poll_voter_id: i32,
) -> Result<usize> {
    Ok(diesel::delete(
        vr_tbl::table.filter(vr_tbl::poll_voter_id.eq(poll_voter_id)),
    )
    .execute(conn)?)
}

// -------------------------------------------------------------- pollwinners --

/// `PollWinners.read_poll_winner_id(poll_id)` — `Ok(None)` when no
/// winner row exists yet (computing on demand in the python code),
/// `Ok(Some(id))` when stored, `Err(NotFound)` when the poll itself
/// does not exist.
pub fn read_poll_winner_id(
    conn: &mut MysqlConnection,
    poll_id: i32,
) -> Result<Option<i32>> {
    use crate::schema::polls as poll_tbl;

    let count: i64 = poll_tbl::table
        .filter(poll_tbl::id.eq(poll_id))
        .count()
        .first::<i64>(conn)?;
    if count == 0 {
        return Err(crate::errors::DbError::NotFound);
    }

    let row = pw_tbl::table
        .filter(pw_tbl::poll_id.eq(poll_id))
        .first::<PollWinner>(conn);
    match row {
        Ok(w) => Ok(w.option_id),
        Err(_) => Ok(None),
    }
}

/// `PollWinners.build_from_fields(poll_id=..., option_id=...)
/// .get_or_create()` (rcv_tally winner storage).
pub fn save_poll_winner(
    conn: &mut MysqlConnection,
    poll_id: i32,
    option_id: i32,
) -> Result<PollWinner> {
    let existing = pw_tbl::table
        .filter(pw_tbl::poll_id.eq(poll_id))
        .filter(pw_tbl::option_id.eq(Some(option_id)))
        .first::<PollWinner>(conn);
    match existing {
        Ok(row) => Ok(row),
        Err(_) => {
            diesel::insert_into(pw_tbl::table)
                .values((
                    pw_tbl::poll_id.eq(poll_id),
                    pw_tbl::option_id.eq::<Option<i32>>(Some(option_id)),
                ))
                .execute(conn)?;
            pw_tbl::table
                .filter(pw_tbl::poll_id.eq(poll_id))
                .filter(pw_tbl::option_id.eq(Some(option_id)))
                .first::<PollWinner>(conn)
                .or_else(|e| Err(crate::errors::DbError::from(e)))
        }
    }
}

/// `PollWinners.delete().where(poll == poll_id)` (bot.py closing a
/// poll clears the stored winner).
pub fn delete_for_poll(conn: &mut MysqlConnection, poll_id: i32) -> Result<()> {
    diesel::delete(pw_tbl::table.filter(pw_tbl::poll_id.eq(poll_id)))
        .execute(conn)?;
    Ok(())
}
