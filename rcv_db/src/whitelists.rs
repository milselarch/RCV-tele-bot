
//! Whitelist tables — ports of `ChatWhitelist` /
//! `UsernameWhitelist` in `database/database.py`.

use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use crate::models::{
    ChatWhitelist, NewChatWhitelist, NewUsernameWhitelist, UsernameWhitelist,
};
use crate::schema::{
    chatwhitelist as cw_tbl, usernamewhitelist as uw_tbl,
};
use crate::Result;

// ------------------------------------------------------------ chatwhitelist

/// `ChatWhitelist.build_from_fields(poll_id=..., chat_id=...)
/// .get_or_create()` (tele_helpers registration flow).
/// Returns `(row, created)`.
pub fn get_or_create(
    conn: &mut MysqlConnection,
    poll_id: i32,
    chat_id: i64,
) -> Result<(ChatWhitelist, bool)> {
    let existing = cw_tbl::table
        .filter(cw_tbl::poll_id.eq(poll_id))
        .filter(cw_tbl::chat_id.eq(chat_id))
        .first::<ChatWhitelist>(conn);
    match existing {
        Ok(row) => Ok((row, false)),
        Err(diesel::result::Error::NotFound) => {
            diesel::insert_into(cw_tbl::table)
                .values((
                    cw_tbl::poll_id.eq(poll_id),
                    cw_tbl::chat_id.eq(chat_id),
                    cw_tbl::broadcasted.eq(false),
                ))
                .execute(conn)?;
            let row = cw_tbl::table
                .filter(cw_tbl::poll_id.eq(poll_id))
                .filter(cw_tbl::chat_id.eq(chat_id))
                .first::<ChatWhitelist>(conn)?;
            Ok((row, true))
        }
        Err(e) => Err(e.into()),
    }
}

/// `ChatWhitelist.is_whitelisted(poll_id, chat_id)`
pub fn is_whitelisted(
    conn: &mut MysqlConnection,
    poll_id: i32,
    chat_id: i64,
) -> Result<bool> {
    let n: i64 = cw_tbl::table
        .filter(cw_tbl::poll_id.eq(poll_id))
        .filter(cw_tbl::chat_id.eq(chat_id))
        .count()
        .first::<i64>(conn)?;
    Ok(n > 0)
}

/// `ChatWhitelist.get((poll == poll_id) & (chat_id == ...))`
/// (tele_helpers broadcast path).
pub fn get(conn: &mut MysqlConnection, poll_id: i32, chat_id: i64) -> Result<ChatWhitelist> {
    cw_tbl::table
        .filter(cw_tbl::poll_id.eq(poll_id))
        .filter(cw_tbl::chat_id.eq(chat_id))
        .first::<ChatWhitelist>(conn)
        .or_else(|_| Err(crate::errors::DbError::NotFound))
}

/// `ChatWhitelist.rows.batch_insert(rows).execute()`
/// (helpers/chat_contexts.py) — plain INSERT; the unique
/// `(poll_id, chat_id)` index enforces no-duplicates like in python.
pub fn batch_insert(conn: &mut MysqlConnection, rows: &[NewChatWhitelist]) -> Result<()> {
    if rows.is_empty() {
        return Ok(());
    }
    let owned: Vec<_> = rows
        .iter()
        .map(|r| {
            (
                cw_tbl::poll_id.eq(r.poll_id),
                cw_tbl::chat_id.eq(r.chat_id),
                cw_tbl::broadcasted.eq(false),
            )
        })
        .collect();
    diesel::insert_into(cw_tbl::table)
        .values(owned)
        .execute(conn)?;
    Ok(())
}

// ---------------------------------------------------------- usernamewhitelist

/// `UsernameWhitelist.rows.batch_insert(rows).execute()`
/// (helpers/chat_contexts.py).
pub fn usernamewhitelist_batch_insert(
    conn: &mut MysqlConnection,
    rows: &[NewUsernameWhitelist],
) -> Result<()> {
    if rows.is_empty() {
        return Ok(());
    }
    let owned: Vec<_> = rows
        .iter()
        .map(|r| {
            (
                uw_tbl::username.eq(r.username.clone()),
                uw_tbl::poll_id.eq(r.poll_id),
                uw_tbl::user_id.eq(r.user_id),
            )
        })
        .collect();
    diesel::insert_into(uw_tbl::table)
        .values(owned)
        .execute(conn)?;
    Ok(())
}

/// `UsernameWhitelist.select().where(poll == poll_id)`
/// (bot.py whitelist listing: returns the whitelisted usernames).
pub fn usernames_for_poll(conn: &mut MysqlConnection, poll_id: i32) -> Result<Vec<String>> {
    Ok(
        uw_tbl::table
            .filter(uw_tbl::poll_id.eq(poll_id))
            .select(uw_tbl::username)
            .order(uw_tbl::id.asc())
            .load::<String>(conn)?,
    )
}

/// `UsernameWhitelist.select().where(poll == poll_id)` as full rows.
pub fn rows_for_poll(conn: &mut MysqlConnection, poll_id: i32) -> Result<Vec<UsernameWhitelist>> {
    Ok(
        uw_tbl::table
            .filter(uw_tbl::poll_id.eq(poll_id))
            .order(uw_tbl::id.asc())
            .load::<UsernameWhitelist>(conn)?,
    )
}
