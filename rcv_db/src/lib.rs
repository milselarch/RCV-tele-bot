//! # rcv_db — Rust port of the rcv_bot database layer
//!
//! This crate ports the peewee/MariaDB database layer of `rcv_bot`
//! (`database/*.py`) to Rust using diesel (mysql backend) as the driver,
//! targeting MariaDB (mysql-compatible protocol) for deployment.
//!
//! Modules mirror the python modules:
//!
//! | python module                        | rust module                        |
//! |--------------------------------------|------------------------------------|
//! | `database/setup.py` (`initialize_db`, `db.atomic()`) | `connection`     |
//! | peewee `Proxy` reconnect behaviour    | `pool` (`r2d2`)                    |
//! | `database/users.py`                  | `users`                            |
//! | `database/payments.py`               | `payments`                         |
//! | `database/callback_context_state.py` | `contexts`                         |
//! | `database/message_context_state.py`  | `contexts`                         |
//! | `Polls`                              | `polls`                            |
//! | `PollOptions`, `PollVoters`, `PollWinners`, `VoteRankings` | `vote_rows` |
//! | `ChatWhitelist`, `UsernameWhitelist` | `whitelists`                       |
//! | `SupportTickets`                     | `payments`                         |
//! | `helpers/constants.py` (backlogs)    | `constants`                        |
//! | `database/subscription_tiers.py`     | `types`                            |
//!
//! The python layer is built around `database_proxy` (a peewee Proxy) and
//! a per-query wrapper API (`build_from_fields(...).get_or_create()` & co,
//! see `database/db_helpers.py`). The rust side mirrors that API with plain
//! free functions that take a connection (or open transaction) as their
//! first argument, e.g.:
//!
//! ```no_run
//! use rcv_db::prelude::*;
//!
//! # fn main() -> Result<()> {
//! // host, port, user, password, database — user/password/db are
//! // percent-encoded for you, and the port is explicit.
//! let mut conn = connect("127.0.0.1", 3306, "rcv_user", "hunter2", "rcv_test")?;
//! // or from a DSN:
//! // let mut conn = connect_url("mysql://rcv_user:hunter2@127.0.0.1:3306/rcv_test")?;
//!
//! let (user, created) = users::get_or_create_by_tele_id(&mut conn, 123, Some("alice".into()))?;
//! let poll = polls::create(&mut conn, &NewPoll::new(
//!     "Best pizza topping?",
//!     user.id,
//!     now(),
//!     now() + chrono::Duration::days(1),
//! ))?;
//! let _ = (created, poll);
//! # Ok(())
//! # }
//! ```
//!
//! Errors that the python code reports as `DoesNotExist` map to
//! [`errors::DbError::NotFound`]; anything else is propagated, except that a
//! failure to reach the server is [`errors::DbError::Connection`] and reports
//! itself as retryable via `DbError::is_retryable()`.
//!
//! Timestamps are UTC everywhere (see [`connection::now`]): the python backend
//! must also write UTC to these tables.

pub mod connection;
pub mod constants;
pub mod contexts;
pub mod errors;
pub mod models;
pub mod payments;
pub mod polls;
pub mod pool;
pub mod sql;
pub mod schema;
pub mod types;
pub mod users;
pub mod vote_rows;
pub mod whitelists;

/// Re-exported so downstream crates (e.g. the pyo3 bridge) can name the
/// connection type without depending on diesel directly.
pub use diesel::MysqlConnection;

pub mod prelude {
    pub use crate::connection::{
        atomic, connect, connect_url, now, ConnectionHandle, DEFAULT_PORT,
    };
    pub use crate::contexts as context_state;
    pub use crate::errors::DbError;
    pub use crate::{Result, Result as DbResult};
    pub use crate::models::*;
    pub use crate::types::*;

    /// Module access for the operational fns (mirrors the python
    /// `import database as db` style).
    pub use crate::{contexts, payments, polls, pool, sql, users, vote_rows, whitelists};
    pub use crate::pool::{DbPool, PoolConfig, PooledConn};
}

pub use errors::DbError;

/// Result alias for functions in this crate:
/// `Err(DbError::NotFound)` corresponds to peewee `DoesNotExist`.
pub type Result<T> = std::result::Result<T, DbError>;
