//! Row / parameter structs.
//!
//! Field names and types mirror the production schema (see [`crate::schema`]).
//! Insert structs omit every column that is `NOT NULL` without a DB-level
//! default, because MariaDB `STRICT_TRANS_TABLES` rejects inserts that leave
//! such columns unset — the caller must supply them explicitly.

use diesel::prelude::*;
use diesel::{Insertable, Queryable};
use crate::errors::DbError;
use crate::types::SubscriptionTiers;

// ---------------------------------------------------------------------------
// users
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct User {
    pub id: i64,
    pub tele_id: i64,
    pub username: Option<String>,
    pub credits: i32,
    pub subscription_tier: i32,
    pub deleted_at: Option<chrono::NaiveDateTime>,
}

impl User {
    /// Soft-deleted? (mirrors `Users.is_deleted`).
    pub fn is_deleted(&self) -> bool {
        self.deleted_at.is_some()
    }
    /// The subscription tier as a typed enum (mirrors
    /// `Users.get_subscription_tier`).
    pub fn subscription_tier_enum(&self) -> Result<SubscriptionTiers, crate::types::SubscriptionTierError> {
        self.subscription_tier.try_into()
    }
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::users)]
pub struct NewUser {
    pub tele_id: i64,
    pub username: Option<String>,
    /// `INT NOT NULL` — no DB default; always supplied.
    pub credits: i32,
    /// `INT NOT NULL` — no DB default; always supplied.
    pub subscription_tier: i32,
}

impl NewUser {
    /// A fresh account with zero credits on the free tier.
    pub fn new(tele_id: i64, username: Option<String>) -> Self {
        Self { tele_id, username, credits: 0, subscription_tier: 0 }
    }
}

/// Atomic partial update. `None` = leave unchanged. Nullable columns use a
/// double `Option`: `None` = leave unchanged, `Some(None)` = set to `NULL`,
/// `Some(v)` = set to `v`.
#[derive(AsChangeset, Debug, Default, Clone, PartialEq)]
#[diesel(table_name = crate::schema::users)]
pub struct UserUpdate {
    pub username: Option<Option<String>>,
    pub credits: Option<i32>,
    pub subscription_tier: Option<i32>,
    pub deleted_at: Option<Option<chrono::NaiveDateTime>>,
}

// ---------------------------------------------------------------------------
// polls
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct Poll {
    pub id: i32,
    /// Production column is `desc`; the Python model aliases it as `question`.
    pub desc: String,
    pub close_time: chrono::NaiveDateTime,
    pub open_time: chrono::NaiveDateTime,
    pub closed: bool,
    pub open_registration: bool,
    pub auto_refill: bool,
    pub creator_id: i64,
    pub max_voters: i32,
    pub num_voters: i32,
    pub num_votes: i32,
    pub deleted_voters: i32,
    pub vote_algorithm: i16,
}

impl Poll {
    /// Mirrors `Polls.num_active_voters` = `num_voters - deleted_voters`.
    pub fn num_active_voters(&self) -> i32 {
        self.num_voters - self.deleted_voters
    }
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::polls)]
pub struct NewPoll {
    /// The question text; the DB stores it in the `desc` column.
    pub desc: String,
    /// `DATETIME NOT NULL` in the live schema.
    pub close_time: chrono::NaiveDateTime,
    pub open_time: chrono::NaiveDateTime,
    pub closed: bool,
    /// `SMALLINT` (migration 002); defaults to the first elimination strategy.
    pub vote_algorithm: i16,
    pub open_registration: bool,
    pub auto_refill: bool,
    pub creator_id: i64,
    pub max_voters: i32,
    // The three counter columns are deliberately NOT caller-settable: they are
    // `INT NOT NULL` with no DB default, so a manually-built `NewPoll` that
    // forgot one would fail under `STRICT_TRANS_TABLES`. `new()` always zeroes
    // them, matching peewee's client-side defaults.
    pub(crate) num_voters: i32,
    pub(crate) num_votes: i32,
    pub(crate) deleted_voters: i32,
}

impl NewPoll {
    /// A brand-new open poll with the production defaults:
    /// `closed = false`, `vote_algorithm = 0`, `open_registration = false`,
    /// `auto_refill = false`, `max_voters = 10`, and all three counters at 0.
    ///
    /// The configuration fields are public, so a caller that needs a different
    /// starting state can overwrite them before inserting.
    pub fn new(
        desc: impl Into<String>,
        creator_id: i64,
        open_time: chrono::NaiveDateTime,
        close_time: chrono::NaiveDateTime,
    ) -> Self {
        Self {
            desc: desc.into(),
            close_time,
            open_time,
            closed: false,
            vote_algorithm: 0,
            open_registration: false,
            auto_refill: false,
            creator_id,
            max_voters: 10,
            num_voters: 0,
            num_votes: 0,
            deleted_voters: 0,
        }
    }
}

/// Atomic partial update. `None` = leave unchanged. `close_time` is `NOT NULL`
/// in production, so a single `Option` (skip-or-set) is sufficient.
#[derive(AsChangeset, Debug, Default, Clone, PartialEq)]
#[diesel(table_name = crate::schema::polls)]
pub struct PollUpdate {
    pub desc: Option<String>,
    pub close_time: Option<chrono::NaiveDateTime>,
    pub closed: Option<bool>,
    pub vote_algorithm: Option<i16>,
    pub open_registration: Option<bool>,
    pub auto_refill: Option<bool>,
    pub max_voters: Option<i32>,
    pub num_voters: Option<i32>,
    pub num_votes: Option<i32>,
    pub deleted_voters: Option<i32>,
}

/// Read-only poll summary (mirrors `database/database.py::PollMetadata`).
#[derive(Debug, Clone, PartialEq)]
pub struct PollMetadata {
    pub id: i32,
    pub question: String,
    /// Raw `polls.num_voters` (includes soft-deleted voters).
    pub num_voters: i32,
    /// Raw `polls.deleted_voters`.
    pub num_deleted: i32,
    /// `num_voters - deleted_voters` — the value the tally needs.
    pub num_active_voters: i32,
    /// Number of voters who have actually cast a vote.
    pub num_votes: i32,
    pub max_voters: i32,
    pub open_registration: bool,
    pub closed: bool,
    pub close_time: chrono::NaiveDateTime,
    pub open_time: chrono::NaiveDateTime,
}

// ---------------------------------------------------------------------------
// polloptions
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct PollOption {
    pub id: i32,
    pub poll_id: i32,
    pub option_name: String,
    pub option_number: i32,
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::polloptions)]
pub struct NewPollOption {
    pub poll_id: i32,
    pub option_name: String,
    pub option_number: i32,
}

impl NewPollOption {
    pub fn new(poll_id: i32, option_name: impl Into<String>, option_number: i32) -> Self {
        Self { poll_id, option_name: option_name.into(), option_number }
    }
}

// ---------------------------------------------------------------------------
// pollvoters
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct PollVoter {
    pub id: i32,
    pub poll_id: i32,
    /// `NULL` after the account is deleted (soft-delete).
    pub user_id: Option<i64>,
    pub voted: bool,
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::pollvoters)]
pub struct NewPollVoter {
    pub poll_id: i32,
    /// `NULL` = deleted account.
    pub user_id: Option<i64>,
    /// `TINYINT(1) NOT NULL` with no DB default — must always be supplied.
    pub voted: bool,
}

impl NewPollVoter {
    /// A not-yet-voted registration.
    pub fn new(poll_id: i32, user_id: Option<i64>) -> Self {
        Self { poll_id, user_id, voted: false }
    }
}

// ---------------------------------------------------------------------------
// voterankings
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct VoteRanking {
    pub id: i32,
    pub poll_voter_id: i32,
    pub option_id: Option<i32>,
    /// Negative sentinel: abstain/withhold.
    pub special_value: Option<i32>,
    pub ranking: i32,
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::voterankings)]
pub struct NewVoteRanking {
    pub poll_voter_id: i32,
    pub option_id: Option<i32>,
    pub special_value: Option<i32>,
    pub ranking: i32,
}

impl NewVoteRanking {
    /// Build a ranking row, enforcing the exactly-one-of invariant
    /// (`option_id XOR special_value`). Returns a [`DbError`] on violation
    /// instead of panicking (library-safe).
    pub fn new(
        poll_voter_id: i32,
        option_id: Option<i32>,
        special_value: Option<i32>,
        ranking: i32,
    ) -> Result<Self, DbError> {
        let valid_special = special_value.map(|s| s < 0).unwrap_or(false);
        let has_option = option_id.is_some();
        if has_option && valid_special {
            return Err(DbError::Internal(
                "vote ranking must set exactly one of option_id / special_value(<0)".into(),
            ));
        }
        if !has_option && !valid_special {
            return Err(DbError::Internal(
                "vote ranking must set exactly one of option_id / special_value(<0)".into(),
            ));
        }
        Ok(Self { poll_voter_id, option_id, special_value, ranking })
    }
}

// ---------------------------------------------------------------------------
// pollwinners
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct PollWinner {
    pub id: i32,
    pub poll_id: i32,
    /// `NULL` = tie / no winner.
    pub option_id: Option<i32>,
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::pollwinners)]
pub struct NewPollWinner {
    pub poll_id: i32,
    pub option_id: Option<i32>,
}

// ---------------------------------------------------------------------------
// chatwhitelist
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct ChatWhitelist {
    pub id: i32,
    pub poll_id: i32,
    pub chat_id: i64,
    pub broadcasted: bool,
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::chatwhitelist)]
pub struct NewChatWhitelist {
    pub poll_id: i32,
    pub chat_id: i64,
    /// `TINYINT(1) NOT NULL` with no DB default — must always be supplied.
    pub broadcasted: bool,
}

impl NewChatWhitelist {
    /// A whitelisted chat that has not been broadcast to yet.
    pub fn new(poll_id: i32, chat_id: i64) -> Self {
        Self { poll_id, chat_id, broadcasted: false }
    }
}

// ---------------------------------------------------------------------------
// usernamewhitelist
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct UsernameWhitelist {
    pub id: i32,
    pub username: String,
    pub poll_id: i32,
    /// `NULL` = registered but not yet linked to a user.
    pub user_id: Option<i64>,
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::usernamewhitelist)]
pub struct NewUsernameWhitelist {
    pub username: String,
    pub poll_id: i32,
    /// `NULL` = unlinked.
    pub user_id: Option<i64>,
}

// ---------------------------------------------------------------------------
// payments
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct Payment {
    pub id: i32,
    pub user_id: i64,
    pub telegram_payment_charge_id: String,
    pub amount: i32,
    pub paid: bool,
    pub processed: bool,
    pub invoice_payload: String,
    pub created_at: chrono::NaiveDateTime,
    pub refunded_at: Option<chrono::NaiveDateTime>,
    pub refund_amount: i32,
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::payments)]
pub struct NewPayment {
    pub user_id: i64,
    /// `VARCHAR NOT NULL` — no DB default.
    pub telegram_payment_charge_id: String,
    pub amount: i32,
    /// `TEXT NOT NULL` — no DB default.
    pub invoice_payload: String,
}

impl NewPayment {
    /// A new (unpaid, unprocessed) payment with empty charge/payload strings.
    ///
    /// # Warning
    /// Stores empty strings for `telegram_payment_charge_id` and
    /// `invoice_payload`. You must update both via `payments::update`
    /// before the payment is considered complete; an empty charge id is
    /// indistinguishable from a legitimate empty value in queries.
    /// Prefer [`NewPayment::new_with_charge`] when you have both values
    /// at creation time.
    #[deprecated(note = "use NewPayment::new_with_charge to avoid storing empty charge/payload strings")]
    pub fn new(user_id: i64, amount: i32) -> Self {
        Self {
            user_id,
            telegram_payment_charge_id: String::new(),
            amount,
            invoice_payload: String::new(),
        }
    }

    /// A new (unpaid, unprocessed) payment with explicit charge id and
    /// invoice payload.
    pub fn new_with_charge(
        user_id: i64,
        amount: i32,
        telegram_payment_charge_id: impl Into<String>,
        invoice_payload: impl Into<String>,
    ) -> Self {
        Self {
            user_id,
            telegram_payment_charge_id: telegram_payment_charge_id.into(),
            amount,
            invoice_payload: invoice_payload.into(),
        }
    }
}

/// Atomic partial update. `refunded_at` is nullable, so it uses a double
/// `Option` to allow setting it back to `NULL`.
#[derive(AsChangeset, Debug, Default, Clone, PartialEq)]
#[diesel(table_name = crate::schema::payments)]
pub struct PaymentUpdate {
    pub telegram_payment_charge_id: Option<String>,
    pub amount: Option<i32>,
    pub paid: Option<bool>,
    pub processed: Option<bool>,
    pub invoice_payload: Option<String>,
    pub refunded_at: Option<Option<chrono::NaiveDateTime>>,
    pub refund_amount: Option<i32>,
}

// ---------------------------------------------------------------------------
// supporttickets
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct SupportTicket {
    pub id: i64,
    pub info: String,
    pub is_payment_support: bool,
    pub resolved: bool,
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::supporttickets)]
pub struct NewSupportTicket {
    pub info: String,
    pub is_payment_support: bool,
    pub resolved: bool,
}

impl NewSupportTicket {
    /// An unresolved ticket.
    pub fn new(info: String, is_payment_support: bool) -> Self {
        Self { info, is_payment_support, resolved: false }
    }
}

// ---------------------------------------------------------------------------
// callbackcontextstate / messagecontextstate
// ---------------------------------------------------------------------------

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct CallbackContextStateRow {
    pub id: i64,
    pub user_id: i64,
    pub chat_id: i64,
    pub context_type: String,
    pub state: String,
    pub last_updated_at: chrono::NaiveDateTime,
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::callbackcontextstate)]
pub struct NewCallbackContextState {
    pub user_id: i64,
    pub chat_id: i64,
    pub context_type: String,
    pub state: String,
    pub last_updated_at: chrono::NaiveDateTime,
}

#[derive(Queryable, Debug, Clone, PartialEq)]
pub struct MessageContextStateRow {
    pub id: i64,
    pub user_id: i64,
    pub message_id: i64,
    pub context_type: String,
    pub state: String,
    pub last_updated_at: chrono::NaiveDateTime,
}

#[derive(Insertable, Debug, Clone, PartialEq)]
#[diesel(table_name = crate::schema::messagecontextstate)]
pub struct NewMessageContextState {
    pub user_id: i64,
    pub message_id: i64,
    pub context_type: String,
    pub state: String,
    pub last_updated_at: chrono::NaiveDateTime,
}
