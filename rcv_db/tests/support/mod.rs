//! Shared harness for the integration tests.
//!
//! * The suite **fails** (never silently skips) when `RCV_DB_TEST_URL` is
//!   unset, so CI cannot go green without a real database.
//! * The target database name must be `test` or end with `_test`, so the
//!   suite can never drop and recreate the tables of a production database.
//! * Every test takes a process-wide mutex, because all tests share one
//!   database and each one rebuilds the schema.
//! * The schema is loaded from `tests/production_schema.sql`, which is a
//!   `mysqldump` of the tables actually created by the python code path — not
//!   a DDL this crate invented, so column names/nullability/indexes are
//!   exercised exactly as in production.

#![allow(dead_code)]

use std::sync::{Mutex, MutexGuard};

use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use rcv_db::connection::connect_url;

static DB_LOCK: Mutex<()> = Mutex::new(());

const TABLES: [&str; 12] = [
    "voterankings",
    "pollwinners",
    "pollvoters",
    "polloptions",
    "usernamewhitelist",
    "chatwhitelist",
    "payments",
    "supporttickets",
    "callbackcontextstate",
    "messagecontextstate",
    "polls",
    "users",
];

/// Serialise the whole suite and hand back a fresh connection whose database
/// has just been rebuilt from the production fixture.
pub fn acquire() -> (MutexGuard<'static, ()>, MysqlConnection) {
    // A panicking test poisons the mutex; keep going so later tests still run.
    let guard = DB_LOCK.lock().unwrap_or_else(|poisoned| poisoned.into_inner());

    let url = test_url();
    let mut conn = connect_url(&url).expect("connect to RCV_DB_TEST_URL");
    reset_schema(&mut conn);
    (guard, conn)
}

/// The validated test DSN (also used by the pooling tests, which build their
/// own pools rather than borrowing the harness connection).
pub fn test_url() -> String {
    let url = std::env::var("RCV_DB_TEST_URL").expect(
        "RCV_DB_TEST_URL must be set to a mysql:// DSN pointing at a scratch \
         database whose name contains \"test\" (e.g. \
         mysql://rcv:rcv@127.0.0.1:3306/rcv_test). The integration suite \
         refuses to skip, otherwise a missing database would masquerade as a \
         passing build.",
    );
    assert!(!url.trim().is_empty(), "RCV_DB_TEST_URL is empty");

    let name = database_name(&url);
    assert!(
        name == "test" || name.ends_with("_test"),
        "refusing to run against database {name:?}: the name must be \"test\" \
         or end with \"_test\" because this suite drops and recreates every \
         table",
    );
    url
}

fn database_name(url: &str) -> &str {
    let after_slash = url.rsplit('/').next().unwrap_or("");
    after_slash.split(['?', ';']).next().unwrap_or("")
}

fn schema_statements() -> Vec<String> {
    let sql = include_str!("../production_schema.sql");
    let mut out = Vec::new();
    let mut buf = String::new();
    for line in sql.lines() {
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with("--") {
            continue;
        }
        buf.push_str(line);
        buf.push('\n');
        if trimmed.ends_with(';') {
            let stmt = buf.trim().trim_end_matches(';').trim().to_string();
            buf.clear();
            if !stmt.is_empty() {
                out.push(stmt);
            }
        }
    }
    out
}

fn reset_schema(conn: &mut MysqlConnection) {
    diesel::sql_query("SET FOREIGN_KEY_CHECKS = 0")
        .execute(conn)
        .expect("disable FK checks");
    for table in TABLES {
        diesel::sql_query(format!("DROP TABLE IF EXISTS `{table}`"))
            .execute(conn)
            .unwrap_or_else(|e| panic!("drop {table}: {e}"));
    }
    let statements = schema_statements();
    assert!(
        statements.iter().filter(|s| s.starts_with("CREATE TABLE")).count() == 12,
        "production_schema.sql must define exactly 12 tables",
    );
    for stmt in &statements {
        diesel::sql_query(stmt)
            .execute(conn)
            .unwrap_or_else(|e| panic!("failed to apply schema statement:\n{stmt}\n\n{e}"));
    }
    diesel::sql_query("SET FOREIGN_KEY_CHECKS = 1")
        .execute(conn)
        .expect("re-enable FK checks");
}

/// Escape a value for inline SQL (tests only — the crate itself always binds).
pub fn quote(value: &str) -> String {
    format!("'{}'", value.replace('\\', "\\\\").replace('\'', "\\'"))
}

/// Rewrite a timestamp column so pruning cutoffs can be exercised without
/// waiting hours.
pub fn backdate(conn: &mut MysqlConnection, table: &str, column: &str, row_id: i64, ts: chrono::NaiveDateTime) {
    diesel::sql_query(format!(
        "UPDATE `{table}` SET `{column}` = '{}' WHERE id = {row_id}",
        ts.format("%Y-%m-%d %H:%M:%S"),
    ))
    .execute(conn)
    .unwrap_or_else(|e| panic!("backdate {table}.{column}: {e}"));
}

/// Count rows of an arbitrary table (test-side cross-checks).
pub fn count_rows(conn: &mut MysqlConnection, sql: &str) -> i64 {
    #[derive(QueryableByName)]
    struct Count {
        #[diesel(sql_type = diesel::sql_types::BigInt)]
        n: i64,
    }
    let row: Count = diesel::sql_query(sql)
        .get_result(conn)
        .unwrap_or_else(|e| panic!("count query failed: {sql}\n{e}"));
    row.n
}
