//! Error types for the crate.

use thiserror::Error;

/// Unified error type for the database layer.
#[derive(Debug, Error)]
pub enum DbError {
    /// The requested row does not exist.
    #[error("row not found")]
    NotFound,
    /// A low-level database error (connectivity, query, integrity).
    #[error(transparent)]
    Database(#[from] diesel::result::Error),
    /// A semantic / programming error (invalid argument, id conversion).
    #[error("internal error: {0}")]
    Internal(String),
}

impl DbError {
    /// `true` if this is the "row does not exist" case.
    pub fn is_not_found(&self) -> bool {
        matches!(self, DbError::NotFound)
    }
}

/// Convert a diesel query result into a crate result.
///
/// Maps `diesel::result::Error::NotFound` to [`DbError::NotFound`] and wraps
/// every other variant in [`DbError::Database`] (propagated, not swallowed).
pub(crate) fn not_found<T>(
    res: Result<T, diesel::result::Error>,
) -> Result<T, DbError> {
    match res {
        Ok(v) => Ok(v),
        Err(diesel::result::Error::NotFound) => Err(DbError::NotFound),
        Err(other) => Err(DbError::Database(other)),
    }
}


/// A minimal `StdError` used only as the payload for
/// `diesel::result::Error::QueryBuilderError` (see the `From` impl below).
#[derive(Debug, Clone, PartialEq, Eq)]
pub(crate) struct DbErrorCarrier(String);

impl std::fmt::Display for DbErrorCarrier {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}
impl std::error::Error for DbErrorCarrier {}

/// `diesel::Connection::transaction` requires the closure error to convert
/// into `diesel::result::Error`. Pass [`DbError::Database`] through
/// unchanged; wrap the other variants in a `QueryBuilderError` carrying a
/// [`DbErrorCarrier`] (a neutral marker — these are our own errors, not
/// real query-builder failures).
impl From<DbError> for diesel::result::Error {
    fn from(e: DbError) -> Self {
        match e {
            DbError::Database(inner) => inner,
            DbError::NotFound => diesel::result::Error::QueryBuilderError(
                Box::new(DbErrorCarrier(
                    "rcv_db: row not found".to_string(),
                )),
            ),
            DbError::Internal(msg) => diesel::result::Error::QueryBuilderError(
                Box::new(DbErrorCarrier(msg)),
            ),
        }
    }
}
