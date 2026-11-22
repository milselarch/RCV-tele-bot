//! Connection setup — equivalent of `database/setup.py` (`initialize_db`)
//! plus the transaction helper mirroring `db.atomic()`, and the
//! `datetime.datetime.now()` helper the rest of the crate uses.
//!
//! Diesel 2 transactions are managed *on the connection*
//! (`conn.transaction`), so every function in this crate uniformly
//! takes `&mut MysqlConnection`; nesting a closure inside another
//! transaction becomes a savepoint automatically.

use chrono::{NaiveDateTime, Timelike};
use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use crate::errors::DbError;
use crate::Result;

/// Open a connection from a DSN (`DATABASE_URL` style):
/// `mysql://user:pass@host:3306/dbname`
pub fn connect_url(url: &str) -> Result<MysqlConnection> {
    MysqlConnection::establish(url).map_err(|e| {
        DbError::Internal(format!("connection error: {e}"))
    })
}

/// Convenience constructor for a host / user / password / dbname quad.
///
/// The user, password and database name are percent-encoded so that
/// credentials containing `@ : / # ? & = + $ , ;` or non-ASCII characters
/// do not corrupt the DSN. `host` is inserted as-is because it may legitimately
/// contain a `:` port separator.
///
/// ```ignore
/// let conn = rcv_db::connect("127.0.0.1:3306", "rcv_user", "s3cr#t", "ranked_choice_voting")?;
/// ```
pub fn connect(
    host: &str,
    user: &str,
    password: &str,
    dbname: &str,
) -> Result<MysqlConnection> {
    let url = format!(
        "mysql://{}:{}@{}/{}",
        encode_component(user),
        encode_component(password),
        host,
        encode_component(dbname)
    );
    connect_url(&url)
}

/// Percent-encode a component per RFC 3986 §2.1.
///
/// Encodes every byte that is not in the unreserved set
/// (`A-Z a-z 0-9 - _ . ~`) — i.e. all reserved/gen-delims plus `%`, space and
/// every non-ASCII byte (UTF-8). This is required for passwords containing
/// `#`, `?`, `&`, or any non-ASCII characters.
fn encode_component(input: &str) -> String {
    use percent_encoding::{percent_encode as pe, AsciiSet, CONTROLS};
    const COMPONENT: &AsciiSet = &CONTROLS
        .add(b' ')
        .add(b'%')
        .add(b'"')
        .add(b'<')
        .add(b'>')
        .add(b'`')
        .add(b'#')
        .add(b'/')
        .add(b'?')
        .add(b'{')
        .add(b'}')
        .add(b'|')
        .add(b'\\')
        .add(b'^')
        .add(b'[')
        .add(b']')
        .add(b':')
        .add(b'@')
        .add(b'&')
        .add(b'=')
        .add(b'+')
        .add(b'$')
        .add(b',')
        .add(b';');
    pe(input.as_bytes(), COMPONENT).to_string()
}

/// `datetime.datetime.now()` equivalent, truncated to whole seconds.
///
/// The production schema declares every timestamp column as plain `DATETIME`
/// (no fractional-seconds precision), so MariaDB stores second granularity.
/// Truncating here means a value written by `now()` and read back is
/// bit-identical, and a struct returned by a `create()` function always
/// matches the row that was actually stored.
///
/// Uses **UTC**, matching `datetime.now()` only when the host runs in
/// UTC. If your deployment uses a non-UTC timezone, the pruning windows
/// in [`crate::contexts::prune_expired_callback_contexts`] etc. will be
/// off by the UTC offset — set `TZ=UTC` on the host if you need the
/// exact python behavior, or wrap this to return local time.
pub fn now() -> NaiveDateTime {
    chrono::Utc::now()
        .naive_utc()
        .with_nanosecond(0)
        .expect("0 is always a valid nanosecond value")
}

/// Run `f` inside a transaction: commit on `Ok`, rollback on `Err`.
/// Equivalent of python `db.atomic()`.
///
/// `DbError: From<diesel::result::Error>` (via `#[from]`), which satisfies
/// diesel's `E: From<diesel::result::Error>` bound. Diesel hands our own
/// errors back *unchanged* — it only converts errors it raises itself — so a
/// `DbError::NotFound` returned from the closure surfaces as
/// `Err(DbError::NotFound)` and not as a wrapped `Database` error.
pub fn atomic<F, T>(conn: &mut MysqlConnection, f: F) -> Result<T>
where
    F: FnOnce(&mut MysqlConnection) -> Result<T>,
{
    conn.transaction::<T, DbError, _>(f)
}

#[cfg(test)]
mod tests {
    use super::encode_component;

    #[test]
    fn percent_encodes_reserved_and_non_ascii() {
        assert_eq!(encode_component("abcXYZ019-_.~"), "abcXYZ019-_.~");
        assert_eq!(encode_component("p@ss:word"), "p%40ss%3Aword");
        assert_eq!(encode_component("a#b?c&d=e+f$g,h;i"), "a%23b%3Fc%26d%3De%2Bf%24g%2Ch%3Bi");
        assert_eq!(encode_component("100%"), "100%25");
        assert_eq!(encode_component("pä55"), "p%C3%A455");
    }

    #[test]
    fn now_has_second_precision() {
        let ts = super::now();
        assert_eq!(ts.and_utc().timestamp_subsec_nanos(), 0);
    }
}
