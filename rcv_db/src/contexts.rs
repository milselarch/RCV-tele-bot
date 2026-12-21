
//! Context state tables — ports of
//! `database/callback_context_state.py` and
//! `database/message_context_state.py`.
//!
//! The python `SerializableChatContext.save_state` /
//! `SerializableMessageContext.save_state` methods take a pydantic model
//! and store `model_dump()` as JSON; the rust equivalent takes the JSON
//! string directly (see `helpers/chat_contexts.py` for the shapes).

use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use crate::models::{CallbackContextStateRow, MessageContextStateRow};
use crate::schema::{
    callbackcontextstate as cb_tbl, messagecontextstate as msg_tbl,
};
use crate::types::{ChatContextType, MessageContextType};
use crate::Result;

/// `CallbackContextState.build_from_fields(user_id=..., chat_id=...,
/// context_type=...).safe_get()`
pub fn callback_get(
    conn: &mut MysqlConnection,
    user_id: i64,
    chat_id: i64,
    context_type: ChatContextType,
) -> Result<CallbackContextStateRow> {
    crate::errors::not_found(
    cb_tbl::table
        .filter(cb_tbl::user_id.eq(user_id))
        .filter(cb_tbl::chat_id.eq(chat_id))
        .filter(cb_tbl::context_type.eq(context_type.as_db_str()))
        .first::<CallbackContextStateRow>(conn)
    )
}

/// `CallbackContextState.build_from_fields(user_id=..., chat_id=...).safe_get()`
///
/// Looks the row up *without* filtering on `context_type` — the python
/// `extract_chat_context` helper does exactly this to discover which context
/// type the chat is in. Neither context table has a unique key in the
/// production schema, so this returns the first matching row.
pub fn callback_get_for_chat(
    conn: &mut MysqlConnection,
    user_id: i64,
    chat_id: i64,
) -> Result<CallbackContextStateRow> {
    crate::errors::not_found(
    cb_tbl::table
        .filter(cb_tbl::user_id.eq(user_id))
        .filter(cb_tbl::chat_id.eq(chat_id))
        .first::<CallbackContextStateRow>(conn)
    )
}

/// `SerializableChatContext.save_state`:
///
/// 1. delete any *other* context type for this (user, chat) in the same
///    chat,
/// 2. get_or_create the (user, chat_id, context_type) row,
/// 3. update `state` (json) + `last_updated_at = now`.
///
/// All inside one transaction.
pub fn callback_save_state(
    conn: &mut MysqlConnection,
    user_id: i64,
    chat_id: i64,
    context_type: ChatContextType,
    state_json: &str,
) -> Result<CallbackContextStateRow> {
    crate::connection::atomic(conn, |tx| {
        diesel::delete(
            cb_tbl::table
                .filter(cb_tbl::user_id.eq(user_id))
                .filter(cb_tbl::chat_id.eq(chat_id))
                .filter(cb_tbl::context_type.ne(context_type.as_db_str())),
        )
        .execute(tx)?;

        // get existing (user, chat_id, context_type) row or create it.
        // `.optional()` so that only "no such row" becomes `None`; a dropped
        // connection or integrity error must not be misread as "missing row".
        let existing = cb_tbl::table
            .filter(cb_tbl::user_id.eq(user_id))
            .filter(cb_tbl::chat_id.eq(chat_id))
            .filter(cb_tbl::context_type.eq(context_type.as_db_str()))
            .first::<CallbackContextStateRow>(tx)
            .optional()?;
        let ts = crate::connection::now();
        let row = match existing {
            Some(row) => row,
            None => {
                diesel::insert_into(cb_tbl::table)
                    .values((
                        cb_tbl::user_id.eq(user_id),
                        cb_tbl::chat_id.eq(chat_id),
                        cb_tbl::context_type.eq(context_type.as_db_str()),
                        cb_tbl::state.eq(state_json),
                        cb_tbl::last_updated_at.eq(ts),
                    ))
                    .execute(tx)?;
                return callback_get(tx, user_id, chat_id, context_type);
            }
        };

        // context_state.update_state(new_state)
        diesel::update(cb_tbl::table.find(row.id))
            .set((
                cb_tbl::state.eq(state_json),
                cb_tbl::last_updated_at.eq(ts),
            ))
            .execute(tx)?;
        Ok(callback_get(tx, user_id, chat_id, context_type)?)
    })
}

/// `context_state.delete()` — delete a callback context row by primary key
/// (used when the stored `context_type` cannot be parsed).
pub fn callback_delete_by_id(conn: &mut MysqlConnection, id: i64) -> Result<bool> {
    let affected = diesel::delete(cb_tbl::table.find(id)).execute(conn)?;
    Ok(affected > 0)
}

/// `SerializableChatContext.delete_context(user_id, chat_id)` →
/// `bool` (False when there was no row to delete).
pub fn callback_delete_context(
    conn: &mut MysqlConnection,
    user_id: i64,
    chat_id: i64,
    context_type: ChatContextType,
) -> Result<bool> {
    crate::connection::atomic(conn, |tx| {
        match callback_get(tx, user_id, chat_id, context_type) {
            Ok(row) => {
                diesel::delete(cb_tbl::table.find(row.id)).execute(tx)?;
                Ok(true)
            }
            Err(e) if e.is_not_found() => Ok(false),
            Err(e) => Err(e),
        }
    })
}

// ------------------------------------------------------------------ message --

/// `MessageContextState.build_from_fields(user_id=..., message_id=...,
/// context_type=...).safe_get()`
pub fn message_get(
    conn: &mut MysqlConnection,
    user_id: i64,
    message_id: i64,
    context_type: MessageContextType,
) -> Result<MessageContextStateRow> {
    crate::errors::not_found(
    msg_tbl::table
        .filter(msg_tbl::user_id.eq(user_id))
        .filter(msg_tbl::message_id.eq(message_id))
        .filter(msg_tbl::context_type.eq(context_type.as_db_str()))
        .first::<MessageContextStateRow>(conn)
    )
}

/// `MessageContextState.build_from_fields(user_id=..., message_id=...).safe_get()`
pub fn message_get_for_message(
    conn: &mut MysqlConnection,
    user_id: i64,
    message_id: i64,
) -> Result<MessageContextStateRow> {
    crate::errors::not_found(
    msg_tbl::table
        .filter(msg_tbl::user_id.eq(user_id))
        .filter(msg_tbl::message_id.eq(message_id))
        .first::<MessageContextStateRow>(conn)
    )
}

/// `SerializableMessageContext.save_state` — get_or_create the
/// (user, message_id, context_type) row and refresh `state` +
/// `last_updated_at`. (No delete-other-contexts step, unlike the
/// callback-context version.)
pub fn message_save_state(
    conn: &mut MysqlConnection,
    user_id: i64,
    message_id: i64,
    context_type: MessageContextType,
    state_json: &str,
) -> Result<MessageContextStateRow> {
    crate::connection::atomic(conn, |tx| {
        // `.optional()` — see `callback_save_state` for the rationale.
        let existing = msg_tbl::table
            .filter(msg_tbl::user_id.eq(user_id))
            .filter(msg_tbl::message_id.eq(message_id))
            .filter(msg_tbl::context_type.eq(context_type.as_db_str()))
            .first::<MessageContextStateRow>(tx)
            .optional()?;
        let ts = crate::connection::now();
        let row = match existing {
            Some(row) => row,
            None => {
                diesel::insert_into(msg_tbl::table)
                    .values((
                        msg_tbl::user_id.eq(user_id),
                        msg_tbl::message_id.eq(message_id),
                        msg_tbl::context_type.eq(context_type.as_db_str()),
                        msg_tbl::state.eq(state_json),
                        msg_tbl::last_updated_at.eq(ts),
                    ))
                    .execute(tx)?;
                return message_get(tx, user_id, message_id, context_type);
            }
        };

        diesel::update(msg_tbl::table.find(row.id))
            .set((
                msg_tbl::state.eq(state_json),
                msg_tbl::last_updated_at.eq(ts),
            ))
            .execute(tx)?;
        Ok(message_get(tx, user_id, message_id, context_type)?)
    })
}

/// `context_state.delete()` — delete a message context row by primary key.
pub fn message_delete_by_id(conn: &mut MysqlConnection, id: i64) -> Result<bool> {
    let affected = diesel::delete(msg_tbl::table.find(id)).execute(conn)?;
    Ok(affected > 0)
}

/// `SerializableMessageContext.delete_context(user_id, message_id)` → `bool`
pub fn message_delete_context(
    conn: &mut MysqlConnection,
    user_id: i64,
    message_id: i64,
    context_type: MessageContextType,
) -> Result<bool> {
    crate::connection::atomic(conn, |tx| {
        match message_get(tx, user_id, message_id, context_type) {
            Ok(row) => {
                diesel::delete(msg_tbl::table.find(row.id)).execute(tx)?;
                Ok(true)
            }
            Err(e) if e.is_not_found() => Ok(false),
            Err(e) => Err(e),
        }
    })
}

// ------------------------------------------------------------------- prune --

/// `CallbackContextState.prune_expired_contexts` — delete rows not
/// updated within `crate::constants::DELETE_CONTEXTS_BACKLOG` (2h).
pub fn prune_expired_callback_contexts(conn: &mut MysqlConnection) -> Result<()> {
    use crate::constants::DELETE_CONTEXTS_BACKLOG;
    let cutoff = crate::connection::now()
        .checked_sub_signed(DELETE_CONTEXTS_BACKLOG)
        .expect("cutoff within datetime range");
    diesel::delete(
        cb_tbl::table.filter(cb_tbl::last_updated_at.lt(cutoff)),
    )
    .execute(conn)?;
    Ok(())
}

/// `MessageContextState.prune_expired_contexts`
pub fn prune_expired_message_contexts(conn: &mut MysqlConnection) -> Result<()> {
    use crate::constants::DELETE_CONTEXTS_BACKLOG;
    let cutoff = crate::connection::now()
        .checked_sub_signed(DELETE_CONTEXTS_BACKLOG)
        .expect("cutoff within datetime range");
    diesel::delete(
        msg_tbl::table.filter(msg_tbl::last_updated_at.lt(cutoff)),
    )
    .execute(conn)?;
    Ok(())
}
