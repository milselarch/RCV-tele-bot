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
    /// A connection could not be established: refused, timed out, DNS failure,
    /// bad credentials, or a malformed/unreachable DSN.
    ///
    /// Separate from [`DbError::Database`] because the caller's reaction
    /// differs: an inability to reach the server is usually transient and
    /// worth retrying, whereas a failed *query* against a live connection is
    /// not. See [`DbError::is_retryable`].
    #[error("connection failed: {0}")]
    Connection(#[from] diesel::ConnectionError),
    /// A new `pollvoters` registration was refused because the poll is
    /// already at `max_voters`. Not an error in the SQL sense: the caller is
    /// expected to report "voter limit reached" to the user. Never retryable.
    #[error("poll voter limit reached")]
    VoterLimitReached,
    /// The connection pool could not hand out a connection: exhausted past
    /// `connection_timeout`, or the server refused to open a replacement.
    #[error("connection pool: {0}")]
    Pool(#[from] diesel::r2d2::PoolError),
}

impl DbError {
    /// `true` if this is the "row does not exist" case.
    pub fn is_not_found(&self) -> bool {
        matches!(self, DbError::NotFound)
    }

    /// `true` if retrying the same operation on a fresh connection may succeed.
    ///
    /// Yes for:
    /// - [`DbError::Connection`] — the server was unreachable (refused,
    ///   timeout, DNS, credentials not yet propagated);
    /// - [`DbError::Pool`] — every pooled connection was busy past
    ///   `connection_timeout`, or a replacement could not be opened;
    /// - [`DbError::Database`] wrapping a `ClosedConnection` database error
    ///   (server-side `wait_timeout`, proxy/proxy restart, failover — the
    ///   connection died mid-query) or a `SerializationFailure` (deadlock /
    ///   lock-wait victim, which MariaDB expects the client to replay).
    ///
    /// No for [`DbError::NotFound`], [`DbError::Internal`],
    /// [`DbError::VoterLimitReached`] and every other
    /// database error: retrying them just repeats the same failure, and for
    /// a violation (unique/foreign-key/not-null) it may compound it.
    ///
    /// ```ignore
    /// // naive retry loop; use a backoff and a cap in real code
    /// let mut attempts = 0;
    /// loop {
    ///     match poll_once(&pool) {
    ///         Ok(v) => break v,
    ///         Err(e) if e.is_retryable() && attempts < 3 => attempts += 1,
    ///         Err(e) => return Err(e),
    ///     }
    /// }
    /// ```
    pub fn is_retryable(&self) -> bool {
        match self {
            DbError::Connection(_) | DbError::Pool(_) => true,
            DbError::Database(diesel::result::Error::DatabaseError(kind, _)) => matches!(
                kind,
                diesel::result::DatabaseErrorKind::ClosedConnection
                    | diesel::result::DatabaseErrorKind::SerializationFailure
            ),
            _ => false,
        }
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


#[cfg(test)]
mod tests {
    use super::DbError;

    use diesel::result::{DatabaseErrorInformation, DatabaseErrorKind, Error as DieselError};

    #[derive(Debug)]
    struct Info;

    impl DatabaseErrorInformation for Info {
        fn message(&self) -> &str {
            "server has gone away"
        }
        fn details(&self) -> Option<&str> {
            None
        }
        fn hint(&self) -> Option<&str> {
            None
        }
        fn table_name(&self) -> Option<&str> {
            None
        }
        fn column_name(&self) -> Option<&str> {
            None
        }
        fn constraint_name(&self) -> Option<&str> {
            None
        }
        fn statement_position(&self) -> Option<i32> {
            None
        }
    }

    fn db_error(kind: DatabaseErrorKind) -> DbError {
        DbError::Database(DieselError::DatabaseError(kind, Box::new(Info)))
    }

    #[test]
    fn connection_errors_are_retryable() {
        let e = DbError::from(diesel::ConnectionError::BadConnection("gone away".into()));
        assert!(e.is_retryable());
        assert!(!e.is_not_found());
        assert!(e.to_string().contains("gone away"));
    }

    #[test]
    fn stale_connections_and_deadlocks_are_retryable() {
        assert!(db_error(DatabaseErrorKind::ClosedConnection).is_retryable());
        assert!(db_error(DatabaseErrorKind::SerializationFailure).is_retryable());
    }

    #[test]
    fn semantic_errors_are_not_retryable() {
        assert!(!DbError::NotFound.is_retryable());
        assert!(!DbError::Internal("nope".into()).is_retryable());
        assert!(!DbError::Database(DieselError::NotFound).is_retryable());
        assert!(!DbError::Database(DieselError::RollbackTransaction).is_retryable());
        // A data-level violation must never be replayed.
        assert!(!db_error(DatabaseErrorKind::UniqueViolation).is_retryable());
        assert!(!db_error(DatabaseErrorKind::ForeignKeyViolation).is_retryable());
        assert!(!db_error(DatabaseErrorKind::NotNullViolation).is_retryable());
    }
}
