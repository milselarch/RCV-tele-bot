//! `database/users.py` equivalents.

use pyo3::prelude::*;
use pyo3_stub_gen::define_stub_info_gatherer;
use pyo3_stub_gen::derive::gen_stub_pyfunction;
use pyo3::types::{PyDict, PyModule};

use rcv_db::models::{NewUser, UserUpdate};
use rcv_db::users;

use crate::rows::User;
use crate::{check_keys, get_opt, get_tri, with_conn};

#[gen_stub_pyfunction]
#[pyfunction]
pub fn users_get_by_tele_id(py: Python<'_>, tele_id: i64) -> PyResult<User> {
    with_conn(py, |c| users::get_by_tele_id(c, tele_id)).map(|u| User::from(&u))
}

/// `get_or_create` -> `(user, created)`. Atomic (`INSERT IGNORE` + re-select).
#[gen_stub_pyfunction]
#[pyfunction]
#[pyo3(signature = (tele_id, username=None))]
pub fn users_get_or_create_by_tele_id(
    py: Python<'_>,
    tele_id: i64,
    username: Option<String>,
) -> PyResult<(User, bool)> {
    with_conn(py, |c| users::get_or_create_by_tele_id(c, tele_id, username))
        .map(|(u, created)| (User::from(&u), created))
}

/// Fetch by primary key.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn users_get_by_id(py: Python<'_>, user_id: i64) -> PyResult<User> {
    with_conn(py, |c| users::get_by_id(c, user_id)).map(|u| User::from(&u))
}

/// Insert (peewee `Users.create`).
#[gen_stub_pyfunction]
#[pyfunction]
#[pyo3(signature = (tele_id, username=None))]
pub fn users_create(
    py: Python<'_>,
    tele_id: i64,
    username: Option<String>,
) -> PyResult<User> {
    let new_user = NewUser::new(tele_id, username);
    with_conn(py, move |c| users::create(c, &new_user)).map(|u| User::from(&u))
}

/// `Users.build_from_fields(tele_id=..., username=...).select()`.
#[gen_stub_pyfunction]
#[pyfunction]
#[pyo3(signature = (tele_id=None, username=None))]
pub fn users_select(
    py: Python<'_>,
    tele_id: Option<i64>,
    username: Option<&str>,
) -> PyResult<Vec<User>> {
    with_conn(py, |c| users::select(c, tele_id, username))
        .map(|rows| rows.iter().map(User::from).collect())
}

/// Atomic upsert: inserts with defaults, or updates the username in place.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn users_upsert_username(
    py: Python<'_>,
    tele_id: i64,
    username: &str,
) -> PyResult<User> {
    with_conn(py, |c| users::upsert_username(c, tele_id, username)).map(|u| User::from(&u))
}

/// All users with this username (the column is not unique by design).
#[gen_stub_pyfunction]
#[pyfunction]
pub fn users_select_by_username(py: Python<'_>, username: &str) -> PyResult<Vec<User>> {
    with_conn(py, |c| users::select_by_username(c, username))
        .map(|rows| rows.iter().map(User::from).collect())
}

/// Partial update. Each kwarg is optional; `None` means "leave unchanged" for
/// non-nullable columns and `deleted_at=None` means "set to NULL".
#[gen_stub_pyfunction]
#[pyfunction]
#[pyo3(signature = (user_id, **kwargs))]
pub fn users_update(
    py: Python<'_>,
    user_id: i64,
    kwargs: Option<&Bound<'_, PyDict>>,
) -> PyResult<User> {
    check_keys(
        kwargs,
        &["username", "credits", "subscription_tier", "deleted_at"],
    )?;
    let update = UserUpdate {
        username: get_tri(kwargs, "username")?,
        credits: get_opt(kwargs, "credits")?,
        subscription_tier: get_opt(kwargs, "subscription_tier")?,
        deleted_at: get_tri(kwargs, "deleted_at")?,
    };
    with_conn(py, move |c| users::update(c, user_id, &update)).map(|u| User::from(&u))
}

/// Delete the account and its polls atomically (see `users::delete_account`).
#[gen_stub_pyfunction]
#[pyfunction]
pub fn users_delete_account(py: Python<'_>, tele_id: i64) -> PyResult<()> {
    with_conn(py, move |c| {
        let user = users::get_by_tele_id(c, tele_id)?;
        users::delete_account(c, &user)
    })
}

/// Purge accounts soft-deleted longer than `DELETE_USERS_BACKLOG` ago.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn users_prune_deleted_users(py: Python<'_>) -> PyResult<Vec<User>> {
    with_conn(py, users::prune_deleted_users)
        .map(|rows| rows.iter().map(User::from).collect())
}

/// Users whose telegram id is in `tele_ids` (unordered).
#[gen_stub_pyfunction]
#[pyfunction]
pub fn users_select_by_tele_ids(
    py: Python<'_>,
    tele_ids: Vec<i64>,
) -> PyResult<Vec<User>> {
    with_conn(py, move |c| users::select_by_tele_ids(c, &tele_ids))
        .map(|rows| rows.iter().map(User::from).collect())
}

/// Bulk create. `rows` is a list of `(tele_id, username_or_None)`.
/// Duplicate `tele_id`s are ignored (`INSERT IGNORE`), like python's
/// `Users.batch_insert`.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn users_batch_insert(
    py: Python<'_>,
    rows: Vec<(i64, Option<String>)>,
) -> PyResult<()> {
    let users: Vec<NewUser> = rows
        .into_iter()
        .map(|(tele_id, username)| NewUser::new(tele_id, username))
        .collect();
    with_conn(py, move |c| users::batch_insert(c, &users))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(users_get_by_tele_id, m)?)?;
    m.add_function(wrap_pyfunction!(users_get_or_create_by_tele_id, m)?)?;
    m.add_function(wrap_pyfunction!(users_get_by_id, m)?)?;
    m.add_function(wrap_pyfunction!(users_create, m)?)?;
    m.add_function(wrap_pyfunction!(users_select, m)?)?;
    m.add_function(wrap_pyfunction!(users_upsert_username, m)?)?;
    m.add_function(wrap_pyfunction!(users_select_by_username, m)?)?;
    m.add_function(wrap_pyfunction!(users_update, m)?)?;
    m.add_function(wrap_pyfunction!(users_delete_account, m)?)?;
    m.add_function(wrap_pyfunction!(users_prune_deleted_users, m)?)?;
    m.add_function(wrap_pyfunction!(users_batch_insert, m)?)?;
    m.add_function(wrap_pyfunction!(users_select_by_tele_ids, m)?)?;
    Ok(())
}

define_stub_info_gatherer!(stub_info);
