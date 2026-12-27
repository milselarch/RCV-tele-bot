//! Callback/message conversation state (`contexts.rs` in `rcv_db`).

use pyo3::prelude::*;
use pyo3_stub_gen::define_stub_info_gatherer;
use pyo3_stub_gen::derive::gen_stub_pymethods;

use rcv_db::contexts;
use rcv_db::types::{ChatContextType, MessageContextType};

use crate::rows::{CallbackContextState, MessageContextState};
use crate::{Db, to_pyerr, with_conn};

pub(crate) fn chat_ctx(name: &str) -> PyResult<ChatContextType> {
    ChatContextType::from_db_str(name)
        .map_err(|e| to_pyerr(rcv_db::errors::DbError::Internal(format!("{e:?}"))))
}

pub(crate) fn message_ctx(name: &str) -> PyResult<MessageContextType> {
    MessageContextType::from_db_str(name)
        .map_err(|e| to_pyerr(rcv_db::errors::DbError::Internal(format!("{e:?}"))))
}

#[gen_stub_pymethods]
#[pymethods]
impl Db {
    #[staticmethod]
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
    #[staticmethod]
    pub fn callback_context_get_for_chat(
        py: Python<'_>,
        user_id: i64,
        chat_id: i64,
    ) -> PyResult<CallbackContextState> {
        with_conn(py, move |c| contexts::callback_get_for_chat(c, user_id, chat_id))
            .map(|r| CallbackContextState::from(&r))
    }

    /// Save state, dropping the same user+chat rows for *other* context types.
    #[staticmethod]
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

    #[staticmethod]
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
    #[staticmethod]
    pub fn callback_context_delete_by_id(py: Python<'_>, context_id: i64) -> PyResult<bool> {
        with_conn(py, move |c| contexts::callback_delete_by_id(c, context_id))
    }

    #[staticmethod]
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
    #[staticmethod]
    pub fn message_context_get_for_message(
        py: Python<'_>,
        user_id: i64,
        message_id: i64,
    ) -> PyResult<MessageContextState> {
        with_conn(py, move |c| contexts::message_get_for_message(c, user_id, message_id))
            .map(|r| MessageContextState::from(&r))
    }

    /// Delete a message context row by primary key.
    #[staticmethod]
    pub fn message_context_delete_by_id(py: Python<'_>, context_id: i64) -> PyResult<bool> {
        with_conn(py, move |c| contexts::message_delete_by_id(c, context_id))
    }

    #[staticmethod]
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

    #[staticmethod]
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

    #[staticmethod]
    pub fn prune_expired_callback_contexts(py: Python<'_>) -> PyResult<()> {
        with_conn(py, contexts::prune_expired_callback_contexts)
    }

    #[staticmethod]
    pub fn prune_expired_message_contexts(py: Python<'_>) -> PyResult<()> {
        with_conn(py, contexts::prune_expired_message_contexts)
    }
}


define_stub_info_gatherer!(stub_info);
