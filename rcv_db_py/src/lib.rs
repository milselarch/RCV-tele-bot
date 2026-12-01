//! pyo3 bridge: exposes `rcv_db` to the rcv_bot python backend.
//!
//! Design rules (see `docs/rust_db_migration_plan.md`):
//!
//! * python calls **named functions**, never a query builder;
//! * every call releases the GIL and borrows its connection from the shared
//!   `r2d2` pool, so a slow query cannot stall the asyncio loop and a dead
//!   connection is replaced transparently;
//! * rows come back as immutable data (see [`rows`]), not live ORM objects;
//! * `DbError` maps onto a small python exception hierarchy.

mod api;
mod rows;

use std::sync::OnceLock;

use pyo3::create_exception;
use pyo3::exceptions::PyException;
use pyo3::prelude::*;
use pyo3::types::PyDict;

use rcv_db::errors::DbError;
use rcv_db::pool::{self, DbPool};
use rcv_db::MysqlConnection;

create_exception!(rcv_db_py, RcvDbError, PyException, "Base class for rcv_db errors.");
create_exception!(rcv_db_py, NotFound, RcvDbError, "The requested row does not exist.");
create_exception!(rcv_db_py, DatabaseError, RcvDbError, "The database rejected the query.");
create_exception!(rcv_db_py, PoolError, RcvDbError, "No connection could be obtained from the pool.");
create_exception!(rcv_db_py, ConnectionError, RcvDbError, "The database server could not be reached (retryable).");
create_exception!(rcv_db_py, InternalError, RcvDbError, "Semantic failure inside rcv_db.");
create_exception!(rcv_db_py, VoterLimitReached, RcvDbError, "The poll is already at max_voters; the registration was rolled back.");

/// Process-wide connection pool, initialised once by [`api::misc::init_pool`].
static POOL: OnceLock<DbPool> = OnceLock::new();

pub(crate) fn to_pyerr(e: DbError) -> PyErr {
    match e {
        DbError::NotFound => NotFound::new_err("row not found"),
        DbError::Database(e) => DatabaseError::new_err(e.to_string()),
        // Both are transient: see `DbError::is_retryable`. They stay separate
        // types so python code can distinguish "server unreachable / still
        // starting" from "pool saturated".
        DbError::Connection(e) => ConnectionError::new_err(e.to_string()),
        DbError::Pool(e) => PoolError::new_err(e.to_string()),
        DbError::Internal(m) => InternalError::new_err(m),
        DbError::VoterLimitReached => VoterLimitReached::new_err(
            "poll voter limit reached",
        ),
    }
}

fn pool_ref() -> PyResult<&'static DbPool> {
    POOL.get().ok_or_else(|| {
        RcvDbError::new_err(
            "connection pool is not initialised; call rcv_db_py.init_pool(url) first",
        )
    })
}

/// Run `f` against a pooled connection with the GIL released.
pub(crate) fn with_conn<T, F>(py: Python<'_>, f: F) -> PyResult<T>
where
    F: for<'a> FnOnce(&'a mut MysqlConnection) -> Result<T, DbError> + Send,
    T: Send,
{
    let pool = pool_ref()?;
    py.detach(move || {
        let mut conn = pool::get(pool).map_err(to_pyerr)?;
        f(&mut conn).map_err(to_pyerr)
    })
}

// --- kwargs helpers --------------------------------------------------------
//
// `None` in the update structs means "leave this column alone", so a python
// `None` argument cannot be conflated with "not passed". These helpers keep
// the two apart: absent = skip, explicit `None` = set `NULL` (only where the
// column is nullable).

/// Absent or `None` -> `None`; a value -> `Some(value)`.
pub(crate) fn get_opt<'py, T: FromPyObject<'py>>(
    kwargs: Option<&Bound<'py, PyDict>>,
    key: &str,
) -> PyResult<Option<T>> {
    match kwargs {
        Some(d) => match d.get_item(key)? {
            Some(v) if !v.is_none() => Ok(Some(v.extract::<T>()?)),
            _ => Ok(None),
        },
        None => Ok(None),
    }
}

/// Absent -> `None`; `None` -> `Some(None)`; value -> `Some(Some(v))`.
pub(crate) fn get_tri<'py, T: FromPyObject<'py>>(
    kwargs: Option<&Bound<'py, PyDict>>,
    key: &str,
) -> PyResult<Option<Option<T>>> {
    match kwargs {
        Some(d) => match d.get_item(key)? {
            Some(v) => {
                if v.is_none() {
                    Ok(Some(None))
                } else {
                    Ok(Some(Some(v.extract::<T>()?)))
                }
            }
            None => Ok(None),
        },
        None => Ok(None),
    }
}

/// Reject unknown keyword arguments so typos cannot silently no-op.
pub(crate) fn check_keys(
    kwargs: Option<&Bound<'_, PyDict>>,
    allowed: &[&str],
) -> PyResult<()> {
    if let Some(d) = kwargs {
        for (k, _) in d.iter() {
            let key: String = k.extract()?;
            if !allowed.contains(&key.as_str()) {
                return Err(PyErr::new::<pyo3::exceptions::PyTypeError, _>(format!(
                    "unexpected keyword argument {key:?} (allowed: {allowed:?})"
                )));
            }
        }
    }
    Ok(())
}

/// Register the extension module.
#[pymodule]
fn rcv_db_py(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    m.add("RcvDbError", m.py().get_type::<RcvDbError>())?;
    m.add("NotFound", m.py().get_type::<NotFound>())?;
    m.add("DatabaseError", m.py().get_type::<DatabaseError>())?;
    m.add("ConnectionError", m.py().get_type::<ConnectionError>())?;
    m.add("PoolError", m.py().get_type::<PoolError>())?;
    m.add("InternalError", m.py().get_type::<InternalError>())?;
    m.add("VoterLimitReached", m.py().get_type::<VoterLimitReached>())?;

    api::rows::register(m)?;
    api::misc::register(m)?;
    api::users::register(m)?;
    api::polls::register(m)?;
    api::votes::register(m)?;
    api::whitelists::register(m)?;
    api::payments::register(m)?;
    api::contexts::register(m)?;
    Ok(())
}
