//! Connection setup — equivalent of `database/setup.py` (`initialize_db`)
//! plus the transaction helper mirroring `db.atomic()`, and the
//! `datetime.datetime.now()` helper the rest of the crate uses.
//!
//! Diesel 2 transactions are managed *on the connection*
//! (`conn.transaction`), so every function in this crate uniformly
//! takes `&mut MysqlConnection`; nesting a closure inside another
//! transaction becomes a savepoint automatically.

use chrono::NaiveDateTime;
use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use crate::Result;

/// Open a connection from a DSN (`DATABASE_URL` style):
/// `mysql://user:pass@host:3306/dbname`
pub fn connect_url(url: &str) -> Result<MysqlConnection> {
    MysqlConnection::establish(url)
        .map_err(|e| crate::errors::DbError::Internal(format!("connection error: {e}")))
}

/// Convenience constructor for a host/user/pass/dbname quad
/// (mirrors docker-compose: host `mariadb.rcv-bot`, user `rcv_bot`,
/// db `rcv-bot`).
pub fn connect(
    host: &str,
    user: &str,
    password: &str,
    dbname: &str,
) -> Result<MysqlConnection> {
    let url = format!("mysql://{}:{}@{}/{}", percent_encode(user), percent_encode(password), host, dbname);
    connect_url(&url)
}

/// Percent-encode a userinfo component per RFC 3986 §2.1.
///
/// Encodes every byte that is not in the unreserved set
/// (`A-Z a-z 0-9 - _ . ~`) — i.e. `@ : / \ # ? & space` and all
/// non-ASCII bytes (UTF-8). This is required for passwords containing
/// `#`, `?`, `&`, or any non-ASCII characters, which the previous
/// hand-rolled encoder (only `@ : / \ % space`) silently passed
/// through and corrupted the DSN for.
fn percent_encode(input: &str) -> String {
    use percent_encoding::{percent_encode, AsciiSet, CONTROLS};
    // RFC 3986 reserved + gen-delims + space + `%` itself.
    const URL_USERINFO: &AsciiSet = &CONTROLS
        .add(b' ')
        .add(b'%')
        .add(b'#')
        .add(b'/')
        .add(b'?')
        .add(b':')
        .add(b'@')
        .add(b'\\')
        .add(b'&')
        .add(b'=')
        .add(b'+')
        .add(b'$')
        .add(b',')
        .add(b';');
    percent_encode(input.as_bytes(), URL_USERINFO).to_string()
}

/// `datetime.datetime.now()` equivalent used by the python layer for
/// `created_at`/`last_updated_at`/`deleted_at`/`refunded_at`.
///
/// Uses **UTC**, matching `datetime.now()` only when the host runs in
/// UTC. If your deployment uses a non-UTC timezone, the pruning windows
/// in [`crate::contexts::prune_expired_callback_contexts`] etc. will be
/// off by the UTC offset — set `TZ=UTC` on the host if you need the
/// exact python behavior, or wrap this to return local time.
pub fn now() -> NaiveDateTime {
    chrono::Utc::now().naive_utc()
}

/// Run `f` inside a transaction: commit on `Ok`, rollback on `Err`.
/// Equivalent of python `db.atomic()`.
///
/// `DbError` is `#[from]`-convertible from `diesel::result::Error`,
/// so it satisfies diesel's `E: Into<diesel::result::Error>` bound for
/// `Connection::transaction` — closures may return `Result<T, DbError>`
/// directly, matching every function in this crate.
pub fn atomic<F, T>(conn: &mut MysqlConnection, f: F) -> Result<T>
where
    F: FnOnce(&mut MysqlConnection) -> Result<T>,
{
    conn.transaction(|c| f(c)).map_err(crate::errors::DbError::from)
}
