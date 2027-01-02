//! Connection pooling (`r2d2`), the rust equivalent of peewee's
//! `Proxy`-based reconnect behaviour in `database/setup.py`.
//!
//! MariaDB closes connections that sit idle longer than `wait_timeout`
//! (8 hours by default, and far less in front of a proxy or in a container
//! that sleeps). A bare [`MysqlConnection`] held by a long-running process
//! therefore eventually fails with "server has gone away". A [`DbPool`]
//! fixes that: `r2d2` pings a connection before handing it out
//! (`test_on_check_out`, on by default below) and transparently replaces it
//! if the ping fails, so callers never see a dead connection.
//!
//! ```no_run
//! use rcv_db::prelude::*;
//!
//! # fn main() -> Result<()> {
//! // Built once at startup and shared (it is `Send + Sync + Clone` on an `Arc`).
//! let pool = pool::pool("127.0.0.1", 3306, "rcv_user", "hunter2", "rcv_test")?;
//!
//! let mut conn = pool::get(&pool)?;
//! let (user, _created) = users::get_or_create_by_tele_id(&mut conn, 123, None)?;
//!
//! // `atomic` accepts a pooled connection as well as a bare one.
//! atomic(&mut conn, |tx| polls::bump_num_votes(tx, 7))?;
//! # let _ = user;
//! # Ok(())
//! # }
//! ```
//!
//! Connections are handed to the crate's functions unchanged: a
//! [`PooledConn`] derefs to `MysqlConnection`, so `&mut conn` works
//! everywhere a `&mut MysqlConnection` is expected.

use std::time::Duration;

use diesel::mysql::MysqlConnection;
use diesel::r2d2::{ConnectionManager, Pool, PooledConnection};

use crate::connection::build_url;
use crate::errors::DbError;
use crate::Result;

/// A pool of MariaDB connections.
///
/// Cheap to clone (it is an `Arc` internally) and `Send + Sync`, so it can be
/// stored in shared application state and used from multiple threads.
pub type DbPool = Pool<ConnectionManager<MysqlConnection>>;

/// A connection checked out of a [`DbPool`].
///
/// Returned to the pool on drop (including during unwinding, where `r2d2`
/// discards it rather than reusing a possibly half-open transaction).
pub type PooledConn = PooledConnection<ConnectionManager<MysqlConnection>>;

/// Tunables for [`DbPool`] construction.
///
/// The defaults are aimed at a long-running bot: a small pool (the bot is
/// low-concurrency), connections retired well before MariaDB's `wait_timeout`
/// would sever them, and a ping before every checkout.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PoolConfig {
    /// Upper bound on simultaneously open connections. Default 10.
    pub max_size: u32,
    /// Connections to keep open when idle. `None` (the default) lets the pool
    /// shrink to zero, which is what a mostly-idle bot wants.
    pub min_idle: Option<u32>,
    /// How long [`get`] waits for a free connection before failing. Default 30s.
    pub connection_timeout: Duration,
    /// Retire a connection after it has been idle this long. Default 10 min:
    /// far below MariaDB's 8-hour `wait_timeout`, so the pool never holds a
    /// connection long enough for the server to kill it out from under us.
    pub idle_timeout: Option<Duration>,
    /// Hard cap on a connection's total age. Default 30 min.
    pub max_lifetime: Option<Duration>,
    /// Validate a connection with a round-trip ping on every checkout.
    /// Default `true` — this is what turns a server-side
    /// `wait_timeout` kill into an invisible reconnect instead of an error.
    pub test_on_check_out: bool,
}

impl Default for PoolConfig {
    fn default() -> Self {
        Self {
            max_size: 10,
            min_idle: None,
            connection_timeout: Duration::from_secs(30),
            idle_timeout: Some(Duration::from_secs(600)),
            max_lifetime: Some(Duration::from_secs(1800)),
            test_on_check_out: true,
        }
    }
}

impl PoolConfig {
    /// A pool sized for a single-threaded caller (tests, one-off scripts).
    pub fn single(max_size: u32) -> Self {
        Self {
            max_size,
            ..Self::default()
        }
    }
}

/// Build a pool from a DSN (`mysql://user:pass@host:3306/dbname`).
///
/// The first connection is established eagerly, so bad credentials or an
/// unreachable server surface here at startup instead of on the first query
/// — which also means a failing database makes this call **block for up to
/// [`PoolConfig::connection_timeout`]** before returning [`DbError::Pool`].
/// Lower that timeout when failing fast matters more than riding out a blip.
///
/// [`DbError::Pool`] and [`DbError::Connection`] are the two retryable
/// variants: see [`DbError::is_retryable`]. A dropped/replaced connection is
/// already handled by the ping on checkout, so callers only need to retry when
/// [`get`] itself fails.
pub fn pool_url(url: &str) -> Result<DbPool> {
    pool_url_with(url, &PoolConfig::default())
}

/// [`pool_url`] with explicit tunables.
pub fn pool_url_with(url: &str, config: &PoolConfig) -> Result<DbPool> {
    let manager = ConnectionManager::<MysqlConnection>::new(url.to_string());
    configure(manager, config)
}

/// Build a pool from a host / port / user / password / dbname set.
///
/// `host` is a bare hostname and the port is explicit (see
/// [`crate::connection::connect`]; use [`crate::connection::DEFAULT_PORT`] for
/// 3306). User, password and database name are percent-encoded.
pub fn pool(
    host: &str,
    port: u16,
    user: &str,
    password: &str,
    dbname: &str,
) -> Result<DbPool> {
    pool_with(host, port, user, password, dbname, &PoolConfig::default())
}

/// [`pool`] with explicit tunables.
pub fn pool_with(
    host: &str,
    port: u16,
    user: &str,
    password: &str,
    dbname: &str,
    config: &PoolConfig,
) -> Result<DbPool> {
    let url = build_url(host, port, user, password, dbname);
    pool_url_with(&url, config)
}

fn configure(
    manager: ConnectionManager<MysqlConnection>,
    config: &PoolConfig,
) -> Result<DbPool> {
    let pool = Pool::builder()
        .max_size(config.max_size)
        .min_idle(config.min_idle)
        .connection_timeout(config.connection_timeout)
        .idle_timeout(config.idle_timeout)
        .max_lifetime(config.max_lifetime)
        .test_on_check_out(config.test_on_check_out)
        .build(manager)?;
    Ok(pool)
}

/// Check a connection out of the pool.
///
/// Blocks up to [`PoolConfig::connection_timeout`] for one to become
/// available, then pings it (if `test_on_check_out`) and replaces it when the
/// ping fails. Returns [`DbError::Pool`] if no connection could be obtained;
/// that error is retryable in the [`DbError::is_retryable`] sense — the usual
/// cause is a burst of traffic, not a permanent failure.
pub fn get(pool: &DbPool) -> Result<PooledConn> {
    pool.get().map_err(DbError::from)
}
