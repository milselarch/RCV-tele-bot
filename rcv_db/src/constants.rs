//! Maintenance/limitation constants ported from `helpers/constants.py`
//! and the places they are used in the python database layer.

use chrono::Duration;

/// `constants.DELETE_USERS_BACKLOG` (28 days):
/// users soft-deleted (`users.deleted_at`) longer ago are purged
/// by `users::prune_deleted_users`.
pub const DELETE_USERS_BACKLOG: Duration = Duration::days(28);

/// `constants.DELETE_CONTEXTS_BACKLOG` (2 hours):
/// callback/message context rows not updated within this window are
/// purged by `contexts::prune_expired_*`.
pub const DELETE_CONTEXTS_BACKLOG: Duration = Duration::hours(2);

/// `constants.RECEIPT_VALIDITY_BACKLOG` (24 hours):
/// unpaid payment receipts older than 2x this are purged by
/// `payments::prune_expired`; receipts older than this are
/// additionally considered expired (checked by the bot, not the db layer).
pub const RECEIPT_VALIDITY_BACKLOG: Duration = Duration::hours(24);

/// Maximum number of options a poll may have.
pub const POLL_MAX_OPTIONS: u32 = 16;
/// Maximum length (chars) of a poll option name.
pub const POLL_OPTION_MAX_LENGTH: u32 = 100;
/// Maximum length (chars) of the poll question.
pub const MAX_POLL_QUESTION_LENGTH: u32 = 256;
