//! Callback/message conversation state (`contexts.rs` in `rcv_db`).

use pyo3::prelude::*;
use pyo3_stub_gen::define_stub_info_gatherer;
use pyo3_stub_gen::derive::gen_stub_pyfunction;
use pyo3::types::PyModule;

use rcv_db::contexts;
use rcv_db::types::{ChatContextType, MessageContextType};

use crate::rows::{CallbackContextState, MessageContextState};
use crate::{to_pyerr, with_conn};

pub(crate) fn chat_ctx(name: &str) -> PyResult<ChatContextType> {
    ChatContextType::from_db_str(name)
        .map_err(|e| to_pyerr(rcv_db::errors::DbError::Internal(format!("{e:?}"))))
}

pub(crate) fn message_ctx(name: &str) -> PyResult<MessageContextType> {
    MessageContextType::from_db_str(name)
        .map_err(|e| to_pyerr(rcv_db::errors::DbError::Internal(format!("{e:?}"))))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn callback_context_get(
    py: Python<'_>,
    user_id: i64,
    chat_id: i64,
    context_type: &str,
) -> PyResult<CallbackContextState> {
    let ct = chat_ctx(context_type)?;
    with_conn(py, move |c| contexts::callback_get(c, user_id, chat_id, ct))
        .map(|r| CallbackContextState::from(&r))
}

/// `CallbackContextState.build_from_fields(user_id=..., chat_id=...).safe_get()`
/// — no `context_type` filter (used to discover the active context type).
#[gen_stub_pyfunction]
#[pyfunction]
pub fn callback_context_get_for_chat(
    py: Python<'_>,
    user_id: i64,
    chat_id: i64,
) -> PyResult<CallbackContextState> {
    with_conn(py, move |c| contexts::callback_get_for_chat(c, user_id, chat_id))
        .map(|r| CallbackContextState::from(&r))
}

/// Save state, dropping the same user+chat rows for *other* context types.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn callback_context_save_state(
    py: Python<'_>,
    user_id: i64,
    chat_id: i64,
    context_type: &str,
    state_json: &str,
) -> PyResult<CallbackContextState> {
    let ct = chat_ctx(context_type)?;
    let state = state_json.to_string();
    with_conn(py, move |c| {
        contexts::callback_save_state(c, user_id, chat_id, ct, &state)
    })
    .map(|r| CallbackContextState::from(&r))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn callback_context_delete(
    py: Python<'_>,
    user_id: i64,
    chat_id: i64,
    context_type: &str,
) -> PyResult<bool> {
    let ct = chat_ctx(context_type)?;
    with_conn(py, move |c| {
        contexts::callback_delete_context(c, user_id, chat_id, ct)
    })
}

/// Delete a callback context row by primary key.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn callback_context_delete_by_id(py: Python<'_>, context_id: i64) -> PyResult<bool> {
    with_conn(py, move |c| contexts::callback_delete_by_id(c, context_id))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn message_context_get(
    py: Python<'_>,
    user_id: i64,
    message_id: i64,
    context_type: &str,
) -> PyResult<MessageContextState> {
    let ct = message_ctx(context_type)?;
    with_conn(py, move |c| {
        contexts::message_get(c, user_id, message_id, ct)
    })
    .map(|r| MessageContextState::from(&r))
}

/// `MessageContextState.build_from_fields(user_id=..., message_id=...).safe_get()`
#[gen_stub_pyfunction]
#[pyfunction]
pub fn message_context_get_for_message(
    py: Python<'_>,
    user_id: i64,
    message_id: i64,
) -> PyResult<MessageContextState> {
    with_conn(py, move |c| contexts::message_get_for_message(c, user_id, message_id))
        .map(|r| MessageContextState::from(&r))
}

/// Delete a message context row by primary key.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn message_context_delete_by_id(py: Python<'_>, context_id: i64) -> PyResult<bool> {
    with_conn(py, move |c| contexts::message_delete_by_id(c, context_id))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn message_context_save_state(
    py: Python<'_>,
    user_id: i64,
    message_id: i64,
    context_type: &str,
    state_json: &str,
) -> PyResult<MessageContextState> {
    let ct = message_ctx(context_type)?;
    let state = state_json.to_string();
    with_conn(py, move |c| {
        contexts::message_save_state(c, user_id, message_id, ct, &state)
    })
    .map(|r| MessageContextState::from(&r))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn message_context_delete(
    py: Python<'_>,
    user_id: i64,
    message_id: i64,
    context_type: &str,
) -> PyResult<bool> {
    let ct = message_ctx(context_type)?;
    with_conn(py, move |c| {
        contexts::message_delete_context(c, user_id, message_id, ct)
    })
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn prune_expired_callback_contexts(py: Python<'_>) -> PyResult<()> {
    with_conn(py, contexts::prune_expired_callback_contexts)
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn prune_expired_message_contexts(py: Python<'_>) -> PyResult<()> {
    with_conn(py, contexts::prune_expired_message_contexts)
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(callback_context_get, m)?)?;
    m.add_function(wrap_pyfunction!(callback_context_get_for_chat, m)?)?;
    m.add_function(wrap_pyfunction!(callback_context_save_state, m)?)?;
    m.add_function(wrap_pyfunction!(callback_context_delete, m)?)?;
    m.add_function(wrap_pyfunction!(callback_context_delete_by_id, m)?)?;
    m.add_function(wrap_pyfunction!(message_context_get, m)?)?;
    m.add_function(wrap_pyfunction!(message_context_get_for_message, m)?)?;
    m.add_function(wrap_pyfunction!(message_context_save_state, m)?)?;
    m.add_function(wrap_pyfunction!(message_context_delete, m)?)?;
    m.add_function(wrap_pyfunction!(message_context_delete_by_id, m)?)?;
    m.add_function(wrap_pyfunction!(prune_expired_callback_contexts, m)?)?;
    m.add_function(wrap_pyfunction!(prune_expired_message_contexts, m)?)?;
    Ok(())
}

define_stub_info_gatherer!(stub_info);
