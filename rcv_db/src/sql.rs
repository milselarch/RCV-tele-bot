//! Typed expression + loader for `SELECT LAST_INSERT_ID()`.
//!
//! `LAST_INSERT_ID()` is a MySQL/MariaDB built-in; we expose it as a
//! properly typed diesel expression (`BigInt`) so the result
//! deserializes to `i64` without needing untyped-row support.

use diesel::backend::Backend;
use diesel::expression::{AppearsOnTable, Expression, SelectableExpression};
use diesel::query_builder::{AstPass, QueryFragment, QueryId};
use diesel::expression::ValidGrouping;

#[derive(Debug, Clone, Copy, QueryId, ValidGrouping)]
#[allow(non_camel_case_types)]
pub struct LAST_INSERT_ID;

impl Expression for LAST_INSERT_ID {
    type SqlType = diesel::sql_types::BigInt;
}

impl<QS> SelectableExpression<QS> for LAST_INSERT_ID {}

impl<QS> AppearsOnTable<QS> for LAST_INSERT_ID {}

impl<DB> QueryFragment<DB> for LAST_INSERT_ID
where
    DB: Backend,
{
    fn walk_ast<'b>(
        &'b self,
        mut out: AstPass<'_, 'b, DB>,
    ) -> diesel::result::QueryResult<()> {
        out.push_sql("LAST_INSERT_ID()");
        Ok(())
    }
}

/// `SELECT LAST_INSERT_ID()` → `i64`.
pub fn last_insert_id(
    conn: &mut diesel::mysql::MysqlConnection,
) -> crate::Result<i64> {
    use diesel::prelude::*;
    diesel::select(LAST_INSERT_ID)
        .get_result::<i64>(conn)
        .map_err(crate::errors::DbError::from)
}
