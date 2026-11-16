use thiserror::Error;

/// Error type for all database operations.
#[derive(Debug, Error)]
pub enum DbError {
    /// No row matched the query. Maps to peewee `DoesNotExist`
    /// (raised/caught in the python code, e.g. `Users.DoesNotExist`).
    #[error("row not found (peewee DoesNotExist)")]
    NotFound,

    /// A row was expected to exist (or be created) but the query failed
    /// with a duplicate-key or integrity error on the client side.
    #[error("duplicate key / integrity violation: {0}")]
    Integrity(String),

    /// Raw diesel/database error.
    #[error("diesel error: {0}")]
    Query(String),
}

impl From<diesel::result::Error> for DbError {
    fn from(err: diesel::result::Error) -> Self {
        match err {
            diesel::result::Error::NotFound => DbError::NotFound,
            other => DbError::Query(other.to_string()),
        }
    }
}

// `diesel::Connection::transaction` requires the closure's error type to
// convert INTO the backend error (`E: Into<diesel::result::Error>`) so
/// that `crate::Result` closures can run inside `connection::atomic`.
impl From<DbError> for diesel::result::Error {
    fn from(e: DbError) -> Self {
        match e {
            DbError::NotFound => diesel::result::Error::NotFound,
            other => diesel::result::Error::DatabaseError(
                diesel::result::DatabaseErrorKind::UniqueViolation,
                Box::new(format!("{other}")),
            ),
        }
    }
}
