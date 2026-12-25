//! ChatWhitelist / UsernameWhitelist (`whitelists.rs` in `rcv_db`).

use pyo3::prelude::*;
use pyo3_stub_gen::define_stub_info_gatherer;
use pyo3_stub_gen::derive::gen_stub_pyfunction;
use pyo3::types::PyModule;

use rcv_db::models::{NewChatWhitelist, NewUsernameWhitelist};
use rcv_db::whitelists;

use crate::rows::{ChatWhitelist, UsernameWhitelist};
use crate::with_conn;

#[gen_stub_pyfunction]
#[pyfunction]
pub fn chat_whitelist_get_or_create(
    py: Python<'_>,
    poll_id: i32,
    chat_id: i64,
) -> PyResult<(ChatWhitelist, bool)> {
    with_conn(py, move |c| whitelists::get_or_create(c, poll_id, chat_id))
        .map(|(w, created)| (ChatWhitelist::from(&w), created))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn chat_whitelist_is_whitelisted(
    py: Python<'_>,
    poll_id: i32,
    chat_id: i64,
) -> PyResult<bool> {
    with_conn(py, move |c| whitelists::is_whitelisted(c, poll_id, chat_id))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn chat_whitelist_get(
    py: Python<'_>,
    poll_id: i32,
    chat_id: i64,
) -> PyResult<ChatWhitelist> {
    with_conn(py, move |c| whitelists::get(c, poll_id, chat_id))
        .map(|w| ChatWhitelist::from(&w))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn chat_whitelist_batch_insert(
    py: Python<'_>,
    poll_id: i32,
    chat_ids: Vec<i64>,
) -> PyResult<()> {
    let rows: Vec<NewChatWhitelist> = chat_ids
        .into_iter()
        .map(|chat_id| NewChatWhitelist {
            poll_id,
            chat_id,
            broadcasted: false,
        })
        .collect();
    with_conn(py, move |c| whitelists::batch_insert(c, &rows))
}

/// `ChatWhitelist.get(...).delete_instance()` -> whether a row was removed.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn chat_whitelist_delete(py: Python<'_>, poll_id: i32, chat_id: i64) -> PyResult<bool> {
    with_conn(py, move |c| whitelists::remove(c, poll_id, chat_id))
}

/// `rows` is a list of `(username, user_id_or_None)`.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn username_whitelist_batch_insert(
    py: Python<'_>,
    poll_id: i32,
    rows: Vec<(String, Option<i64>)>,
) -> PyResult<()> {
    let rows: Vec<NewUsernameWhitelist> = rows
        .into_iter()
        .map(|(username, user_id)| NewUsernameWhitelist {
            username,
            poll_id,
            user_id,
        })
        .collect();
    with_conn(py, move |c| whitelists::usernamewhitelist_batch_insert(c, &rows))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn username_whitelist_usernames_for_poll(
    py: Python<'_>,
    poll_id: i32,
) -> PyResult<Vec<String>> {
    with_conn(py, move |c| whitelists::usernames_for_poll(c, poll_id))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn username_whitelist_rows_for_poll(
    py: Python<'_>,
    poll_id: i32,
) -> PyResult<Vec<UsernameWhitelist>> {
    with_conn(py, move |c| whitelists::rows_for_poll(c, poll_id))
        .map(|rows| rows.iter().map(UsernameWhitelist::from).collect())
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn username_whitelist_get(
    py: Python<'_>,
    poll_id: i32,
    username: &str,
) -> PyResult<UsernameWhitelist> {
    let username = username.to_string();
    with_conn(py, move |c| whitelists::username_get(c, poll_id, &username))
        .map(|w| UsernameWhitelist::from(&w))
}

/// Resolve, creating an unlinked entry if absent -> `(row, created)`.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn username_whitelist_get_or_create(
    py: Python<'_>,
    poll_id: i32,
    username: &str,
) -> PyResult<(UsernameWhitelist, bool)> {
    let username = username.to_string();
    with_conn(py, move |c| {
        whitelists::usernamewhitelist_get_or_create(c, poll_id, &username)
    })
    .map(|(w, created)| (UsernameWhitelist::from(&w), created))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn username_whitelist_set_user_id(
    py: Python<'_>,
    entry_id: i32,
    user_id: i64,
) -> PyResult<UsernameWhitelist> {
    with_conn(py, move |c| whitelists::set_user_id(c, entry_id, user_id))
        .map(|w| UsernameWhitelist::from(&w))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(chat_whitelist_get_or_create, m)?)?;
    m.add_function(wrap_pyfunction!(chat_whitelist_is_whitelisted, m)?)?;
    m.add_function(wrap_pyfunction!(chat_whitelist_get, m)?)?;
    m.add_function(wrap_pyfunction!(chat_whitelist_delete, m)?)?;
    m.add_function(wrap_pyfunction!(chat_whitelist_batch_insert, m)?)?;
    m.add_function(wrap_pyfunction!(username_whitelist_batch_insert, m)?)?;
    m.add_function(wrap_pyfunction!(username_whitelist_usernames_for_poll, m)?)?;
    m.add_function(wrap_pyfunction!(username_whitelist_rows_for_poll, m)?)?;
    m.add_function(wrap_pyfunction!(username_whitelist_get, m)?)?;
    m.add_function(wrap_pyfunction!(username_whitelist_get_or_create, m)?)?;
    m.add_function(wrap_pyfunction!(username_whitelist_set_user_id, m)?)?;
    Ok(())
}

define_stub_info_gatherer!(stub_info);
