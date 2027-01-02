//! Connection setup — equivalent of `database/setup.py` (`initialize_db`)
//! plus the transaction helper mirroring `db.atomic()`, and the
//! `datetime.datetime.now()` helper the rest of the crate uses.
//!
//! Diesel 2 transactions are managed *on the connection*
//! (`conn.transaction`), so every function in this crate uniformly
//! takes `&mut MysqlConnection`; nesting a closure inside another
//! transaction becomes a savepoint automatically.

use chrono::{NaiveDateTime, Timelike};
use diesel::connection::SimpleConnection;
use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use crate::errors::DbError;
use crate::Result;

/// The MariaDB/MySQL default TCP port, for callers with nothing configured.
pub const DEFAULT_PORT: u16 = 3306;

/// Open a connection from a DSN (`DATABASE_URL` style):
/// `mysql://user:pass@host:3306/dbname`
pub fn connect_url(url: &str) -> Result<MysqlConnection> {
    MysqlConnection::establish(url).map_err(DbError::from)
}

/// Convenience constructor for a host / port / user / password / dbname set.
///
/// The port is an explicit argument rather than part of `host`, so it can never
/// be silently lost or double-specified: `host` must be a bare hostname (IPv4
/// address or DNS name — no `:port`, no scheme). Pass [`DEFAULT_PORT`] when
/// nothing is configured, or use [`connect_url`] for an IPv6 literal.
///
/// The user, password and database name are percent-encoded so that
/// credentials containing `@ : / # ? & = + $ , ;` or non-ASCII characters
/// do not corrupt the DSN.
///
/// ```ignore
/// let conn = rcv_db::connect("127.0.0.1", 3306, "rcv_user", "s3cr#t", "ranked_choice_voting")?;
/// ```
pub fn connect(
    host: &str,
    port: u16,
    user: &str,
    password: &str,
    dbname: &str,
) -> Result<MysqlConnection> {
    connect_url(&build_url(host, port, user, password, dbname))
}

/// Assemble a DSN from its parts, percent-encoding user/password/dbname.
///
/// `host` is inserted as-is and `port` is always appended, so a host that
/// already carries `:port` produces a malformed DSN — pass the bare host.
pub(crate) fn build_url(
    host: &str,
    port: u16,
    user: &str,
    password: &str,
    dbname: &str,
) -> String {
    format!(
        "mysql://{}:{}@{}:{}/{}",
        encode_component(user),
        encode_component(password),
        host,
        port,
        encode_component(dbname)
    )
}

/// Percent-encode a component for use in a DSN.
///
/// The set below encodes everything that could terminate or reinterpret a URL
/// component: `%`, space, `:`, `@`, `/`, `#`, `?`, `&`, `=`, `+`, `$`, `,`,
/// `;`, `[`, `]`, `{`, `}`, `|`, `\\`, `^`, `<>`, `` ` ``, `"`, plus all control
/// characters — and `percent_encode` additionally encodes every non-ASCII byte,
/// so UTF-8 credentials survive.
///
/// Characters that are unreserved in a component (`A-Z a-z 0-9 - _ . ~`) and
/// the remaining sub-delims (`!`, `'`, `(`, `)`, `*`) are passed through: they
/// cannot change how diesel splits the DSN.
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

/// Current **UTC** timestamp, truncated to whole seconds.
///
/// # Contract: every stored timestamp is UTC
///
/// This crate writes UTC and reads timestamps back as the naive `DATETIME`
/// value MariaDB holds — it never converts zones. Two consequences:
///
/// 1. The database stores UTC wall-clock values. The server's `time_zone` /
///    host `TZ` does not affect values written through this crate, but SQL
///    that uses `NOW()` / `CURRENT_TIMESTAMP` server-side produces server-local
///    time and mixes zones, so use `now()` (or a bound parameter) instead of
///    SQL time functions.
/// 2. Anything else writing to the same tables must send UTC too, otherwise
///    comparisons against `now()`-derived cutoffs are off by the offset.
///    Specifically the python backend must run with `TZ=UTC` (or call
///    `datetime.datetime.now(datetime.timezone.utc)` / `utcnow()`): the peewee
///    layer passes naive datetimes straight through, exactly like this crate.
///
/// The production schema declares every timestamp column as plain `DATETIME`
/// (no fractional-seconds precision), so MariaDB stores second granularity.
/// Truncating here means a value written by `now()` and read back is
/// bit-identical, and a struct returned by a `create()` function always
/// matches the row that was actually stored.
pub fn now() -> NaiveDateTime {
    chrono::Utc::now()
        .naive_utc()
        .with_nanosecond(0)
        .expect("0 is always a valid nanosecond value")
}

/// Run a batch of SQL statements exactly as given.
///
/// This is the **only** place the crate executes caller-supplied SQL, and it
/// exists for schema bootstrap (`database/schema.sql`) and for test fixtures
/// (truncating tables, backdating timestamps). Production queries are always
/// built by diesel, never string-formatted.
///
/// MariaDB's protocol allows multi-statement batches, and diesel's
/// `SimpleConnection::batch_execute` uses that, so a whole DDL file can be
/// applied in one round trip. Statements are separated by `;`.
pub fn execute_batch<C>(conn: &mut C, sql: &str) -> Result<()>
where
    C: ConnectionHandle + ?Sized,
{
    conn.as_mysql()
        .batch_execute(sql)
        .map_err(DbError::from)
}

/// Anything [`atomic`] can start a transaction on: a bare
/// [`MysqlConnection`] or a connection checked out of a
/// [`crate::pool::DbPool`]. Implemented so both are interchangeable at every
/// call site.
pub trait ConnectionHandle {
    /// Borrow the underlying connection.
    fn as_mysql(&mut self) -> &mut MysqlConnection;
}

impl ConnectionHandle for MysqlConnection {
    fn as_mysql(&mut self) -> &mut MysqlConnection {
        self
    }
}

impl ConnectionHandle for crate::pool::PooledConn {
    fn as_mysql(&mut self) -> &mut MysqlConnection {
        self
    }
}

/// Run `f` inside a transaction: commit on `Ok`, rollback on `Err`.
/// Equivalent of python `db.atomic()`.
///
/// Accepts either a bare [`MysqlConnection`] or a pooled connection.
///
/// `DbError: From<diesel::result::Error>` (via `#[from]`), which satisfies
/// diesel's `E: From<diesel::result::Error>` bound. Diesel hands our own
/// errors back *unchanged* — it only converts errors it raises itself — so a
/// `DbError::NotFound` returned from the closure surfaces as
/// `Err(DbError::NotFound)` and not as a wrapped `Database` error.
pub fn atomic<C, F, T>(conn: &mut C, f: F) -> Result<T>
where
    C: ConnectionHandle + ?Sized,
    F: FnOnce(&mut MysqlConnection) -> Result<T>,
{
    conn.as_mysql().transaction::<T, DbError, _>(f)
}

#[cfg(test)]
mod tests {
    use super::{build_url, encode_component};

    #[test]
    fn build_url_carries_the_port_explicitly() {
        assert_eq!(
            build_url("db.internal", 3307, "rcv", "p@ss:word", "rcv_test"),
            "mysql://rcv:p%40ss%3Aword@db.internal:3307/rcv_test"
        );
        assert_eq!(
            build_url("127.0.0.1", super::DEFAULT_PORT, "rcv", "rcv", "rcv_test"),
            "mysql://rcv:rcv@127.0.0.1:3306/rcv_test"
        );
    }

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
