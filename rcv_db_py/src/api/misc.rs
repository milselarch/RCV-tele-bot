//! Pool lifecycle and clock.

use std::time::Duration;

use pyo3::prelude::*;
use pyo3_stub_gen::define_stub_info_gatherer;
use pyo3_stub_gen::derive::gen_stub_pyfunction;
use pyo3::types::PyModule;

use rcv_db::pool::{self, PoolConfig};

use crate::{pool_ref, with_conn, RcvDbError, POOL};

/// Initialise the process-wide connection pool. Call once at startup.
///
/// `url` is a DSN such as `mysql://user:pass@127.0.0.1:3306/rcv_bot`.
#[gen_stub_pyfunction]
#[pyfunction]
#[pyo3(signature = (url, max_size=10, min_idle=None, connection_timeout=30.0, idle_timeout=600.0, max_lifetime=1800.0, test_on_check_out=true))]
pub fn init_pool(
    url: &str,
    max_size: u32,
    min_idle: Option<u32>,
    connection_timeout: f64,
    idle_timeout: f64,
    max_lifetime: f64,
    test_on_check_out: bool,
) -> PyResult<()> {
    let cfg = PoolConfig {
        max_size,
        min_idle,
        connection_timeout: Duration::from_secs_f64(connection_timeout),
        idle_timeout: Some(Duration::from_secs_f64(idle_timeout)),
        max_lifetime: Some(Duration::from_secs_f64(max_lifetime)),
        test_on_check_out,
    };
    let new_pool = pool::pool_url_with(url, &cfg).map_err(crate::to_pyerr)?;
    POOL.set(new_pool)
        .map_err(|_| RcvDbError::new_err("init_pool() called more than once"))?;
    Ok(())
}

/// `True` once [`init_pool`] has succeeded.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn is_pool_initialised() -> bool {
    POOL.get().is_some()
}

/// Pool statistics, for health endpoints and tests.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn pool_state() -> PyResult<std::collections::HashMap<String, u32>> {
    let stats = pool_ref()?.state();
    Ok(std::collections::HashMap::from([
        ("connections".to_string(), stats.connections as u32),
        ("idle_connections".to_string(), stats.idle_connections as u32),
    ]))
}

/// Run a batch of SQL statements (semicolon separated) verbatim.
///
/// Only used for schema bootstrap (`database/schema.sql`) and test fixtures —
/// the named API functions are the supported interface for everything else.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn execute_batch(py: Python<'_>, sql: &str) -> PyResult<()> {
    let sql = sql.to_string();
    with_conn(py, move |c| rcv_db::connection::execute_batch(c, &sql))
}

/// The crate's clock (`chrono::Utc::now().naive_utc()`), truncated to seconds.
///
/// **Always UTC.** Every timestamp is stored as a UTC wall-clock value and read
/// back without conversion, so the python side must write UTC too (run it with
/// `TZ=UTC`, or use timezone-aware `datetime.now(timezone.utc)`): the pruning
/// cutoffs compare `now()` against stored values, and a local-time writer
/// skews them by its UTC offset. The MariaDB server's own `time_zone` does not
/// matter as long as nothing uses `NOW()` / `CURRENT_TIMESTAMP` in SQL.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn now() -> chrono::NaiveDateTime {
    rcv_db::connection::now()
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(init_pool, m)?)?;
    m.add_function(wrap_pyfunction!(is_pool_initialised, m)?)?;
    m.add_function(wrap_pyfunction!(pool_state, m)?)?;
    m.add_function(wrap_pyfunction!(execute_batch, m)?)?;
    m.add_function(wrap_pyfunction!(now, m)?)?;
    Ok(())
}

define_stub_info_gatherer!(stub_info);
