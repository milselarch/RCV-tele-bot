//! # rcv_db — Rust port of the rcv_bot database layer
//!
//! This crate ports the peewee/MariaDB database layer of `rcv_bot`
//! (`database/*.py`) to Rust using diesel (mysql backend) as the driver,
//! targeting MariaDB (mysql-compatible protocol) for deployment.
//!
//! Modules mirror the python modules:
//!
//! | python module                      | rust module       |
//! |------------------------------------|-------------------|
//! | `database/database.py` (Polls etc) | `polls`, `chatwhitelist`, `pollvoters`, `usernamewhitelist`, `polloptions`, `voterrankings`, `pollwinners`, `supporttickets` |
//! | `database/users.py`                | `users`           |
//! | `database/payments.py`             | `payments`        |
//! | `database/callback_context_state.py` | `contexts`    |
//! | `database/message_context_state.py` | `contexts`      |
//! | `helpers/constants.py` (backlogs)  | `constants`       |
//!
//! The python layer is built around `database_proxy` (a peewee Proxy) and
//! a per-query wrapper API (`build_from_fields(...).get_or_create()` & co,
//! see `database/db_helpers.py`). The rust side mirrors that API with plain
//! free functions that take a connection (or open transaction) as their
//! first argument, e.g.:
//!
//! ```ignore
//! use rcv_db::prelude::*;
//!
//! let mut conn = rcv_db::connect(DATABASE_URL)?;
//! let (user, created) = users::get_or_create_by_tele_id(&mut conn, 123, Some("alice"))?;
//! ```
//!
//! Errors that the python code reports as `DoesNotExist` map to
//! [`errors::DbError::NotFound`].

pub mod connection;
pub mod constants;
pub mod contexts;
pub mod errors;
pub mod models;
pub mod payments;
pub mod sql;
pub mod polls;
pub mod schema;
pub mod types;
pub mod users;
pub mod vote_rows;
pub mod whitelists;

pub mod prelude {
    pub use crate::connection::{atomic, connect, connect_url, create_tables, now};
    pub use crate::contexts as context_state;
    pub use crate::errors::DbError;
    pub use crate::models::*;
    pub use crate::types::*;

    /// Module access for the operational fns (mirrors the python
    /// `import database as db` style).
    pub use crate::{contexts, payments, polls, users, vote_rows, whitelists};

    pub type Result<T> = std::result::Result<T, crate::errors::DbError>;
}

pub use errors::DbError;

/// Result alias for functions in this crate:
/// `Err(DbError::NotFound)` corresponds to peewee `DoesNotExist`.
pub type Result<T> = std::result::Result<T, DbError>;
