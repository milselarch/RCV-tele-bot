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
    // `created` from a pre-insert existence check: `ON DUPLICATE KEY UPDATE
    // id = id` reports a non-zero affected count even when nothing was
    // inserted, so the count cannot distinguish the two cases. The upsert
    // itself is still atomic and race-safe.
    let existed: bool = diesel::select(diesel::dsl::exists(
        cw_tbl::table.filter(cw_tbl::poll_id.eq(poll_id)).filter(cw_tbl::chat_id.eq(chat_id)),
    ))
    .get_result(conn)?;
    diesel::insert_into(cw_tbl::table)
        .values(NewChatWhitelist::new(poll_id, chat_id))
        .on_conflict(diesel::dsl::DuplicatedKeys)
        .do_nothing()
        .execute(conn)?;
    let row = crate::errors::not_found(
        cw_tbl::table
            .filter(cw_tbl::poll_id.eq(poll_id))
            .filter(cw_tbl::chat_id.eq(chat_id))
            .first::<ChatWhitelist>(conn),
    )?;
    Ok((row, !existed))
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
    crate::errors::not_found(
    cw_tbl::table
        .filter(cw_tbl::poll_id.eq(poll_id))
        .filter(cw_tbl::chat_id.eq(chat_id))
        .first::<ChatWhitelist>(conn)
    )
}

/// `ChatWhitelist.rows.batch_insert(rows).execute()`
/// (helpers/chat_contexts.py) — plain INSERT, not an upsert: the unique
/// `(poll_id, chat_id)` index raises on duplicates exactly like the python
/// original (`insert_many` without `on_conflict_ignore`).
/// `ChatWhitelist.get(...).delete_instance()` — used when the poll creator
/// un-whitelists a chat for self-registration. Returns false if absent.
pub fn remove(
    conn: &mut MysqlConnection,
    poll_id: i32,
    chat_id: i64,
) -> Result<bool> {
    let affected = diesel::delete(
        cw_tbl::table
            .filter(cw_tbl::poll_id.eq(poll_id))
            .filter(cw_tbl::chat_id.eq(chat_id)),
    )
    .execute(conn)?;
    Ok(affected > 0)
}

pub fn batch_insert(conn: &mut MysqlConnection, rows: &[NewChatWhitelist]) -> Result<()> {
    if rows.is_empty() {
        return Ok(());
    }
    diesel::insert_into(cw_tbl::table).values(rows).execute(conn)?;
    Ok(())
}

// ---------------------------------------------------------- usernamewhitelist

/// `UsernameWhitelist.rows.batch_insert(rows).execute()`
/// (helpers/chat_contexts.py) — plain INSERT; duplicates on
/// `(poll_id, username)` raise, matching the python original.
pub fn usernamewhitelist_batch_insert(
    conn: &mut MysqlConnection,
    rows: &[NewUsernameWhitelist],
) -> Result<()> {
    if rows.is_empty() {
        return Ok(());
    }
    diesel::insert_into(uw_tbl::table).values(rows).execute(conn)?;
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

/// `UsernameWhitelist.get(poll_id=..., username=...)`
/// (poll_service registration: resolve a whitelisted username to its row).
pub fn username_get(conn: &mut MysqlConnection, poll_id: i32, username: &str) -> Result<UsernameWhitelist> {
    crate::errors::not_found(
        uw_tbl::table
            .filter(uw_tbl::poll_id.eq(poll_id))
            .filter(uw_tbl::username.eq(username))
            .first::<UsernameWhitelist>(conn)
    )
}

/// `UsernameWhitelist.update(user=user_id).where(id=...)`
/// (poll_service: link a whitelisted username to a registered user).
pub fn set_user_id(conn: &mut MysqlConnection, entry_id: i32, user_id: i64) -> Result<UsernameWhitelist> {
    diesel::update(uw_tbl::table.find(entry_id))
        .set(uw_tbl::user_id.eq(Some(user_id)))
        .execute(conn)?;
    crate::errors::not_found(
        uw_tbl::table.find(entry_id).first::<UsernameWhitelist>(conn)
    )
}

/// Resolve `(poll_id, username)`, inserting the entry with a `NULL` user if
/// it does not exist yet (mirrors the python
/// `UsernameWhitelist.build_from_fields(...).get_or_create()` calls in
/// `poll_service.register_user_id`).
pub fn usernamewhitelist_get_or_create(
    conn: &mut MysqlConnection,
    poll_id: i32,
    username: &str,
) -> Result<(UsernameWhitelist, bool)> {
    let existed: bool = diesel::select(diesel::dsl::exists(
        uw_tbl::table
            .filter(uw_tbl::poll_id.eq(poll_id))
            .filter(uw_tbl::username.eq(username)),
    ))
    .get_result(conn)?;
    diesel::insert_into(uw_tbl::table)
        .values((
            uw_tbl::poll_id.eq(poll_id),
            uw_tbl::username.eq(username),
            uw_tbl::user_id.eq::<Option<i64>>(None),
        ))
        .on_conflict(diesel::dsl::DuplicatedKeys)
        .do_nothing()
        .execute(conn)?;
    let row = crate::errors::not_found(
        uw_tbl::table
            .filter(uw_tbl::poll_id.eq(poll_id))
            .filter(uw_tbl::username.eq(username))
            .first::<UsernameWhitelist>(conn),
    )?;
    Ok((row, !existed))
}
