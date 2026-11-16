//! Row structs mirroring the 12 peewee models.
//!
//! Naming:
//! - `User`, `Poll`, ...      — full row (SELECT result), `diesel::Queryable`
//! - `NewUser`, `NewPoll`, ... — values used for INSERT, `diesel::Insertable`
//! - `*Update`                — partial update sets (peewee
//!   `build_from_fields(...).update(...)`)

use chrono::NaiveDateTime;

// ---------------------------------------------------------------- users ---

/// Row of the `users` table (`database/users.py::Users`).
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(table_name = crate::schema::users, check_for_backend(Mysql))]
#[derive(Debug, Clone, PartialEq)]
pub struct User {
    pub id: i64,
    /// telegram user id
    pub tele_id: i64,
    pub username: Option<String>,
    pub credits: i32,
    /// see [`crate::types::SubscriptionTiers`]
    pub subscription_tier: i32,
    /// soft-delete timestamp (`Users.deleted_at`); None = active
    pub deleted_at: Option<NaiveDateTime>,
}

impl User {
    /// `users.py::Users.is_deleted`
    pub fn is_deleted(&self) -> bool {
        self.deleted_at.is_some()
    }

    /// `users.py::Users.get_subscription_tier` →
    /// `Result<SubscriptionTiers, ValueError>`
    pub fn subscription_tier_enum(
        &self,
    ) -> Result<
        crate::types::SubscriptionTiers,
        crate::types::SubscriptionTierError,
    > {
        self.subscription_tier.try_into()
    }
}

/// `Users.build_from_fields(tele_id=..., username=...)`
#[derive(diesel::Insertable)]
#[diesel(table_name = crate::schema::users, check_for_backend(Mysql))]
#[derive(Debug, Clone)]
pub struct NewUser {
    pub tele_id: i64,
    pub username: Option<String>,
    /// defaults to 0 in the schema
    pub credits: Option<i32>,
    /// defaults to 0 in the schema
    pub subscription_tier: Option<i32>,
}

impl NewUser {
    pub fn new(tele_id: i64, username: Option<String>) -> Self {
        Self {
            tele_id,
            username,
            credits: None,
            subscription_tier: None,
        }
    }
}

/// `Users.build_from_fields(id=...).update(...)` field set.
/// Fields left as `None` are not part of the update.
#[derive(Debug, Clone, Default)]
pub struct UserUpdate {
    pub username: Option<Option<String>>,
    pub credits: Option<i32>,
    pub subscription_tier: Option<i32>,
    /// outer `None` = untouched; `Some(None)` = set `deleted_at` to NULL
    pub deleted_at: Option<Option<NaiveDateTime>>,
}

// ---------------------------------------------------------------- polls ---

/// Row of the `polls` table (`database/database.py::Polls`).
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(table_name = crate::schema::polls, check_for_backend(Mysql))]
#[derive(Debug, Clone, PartialEq)]
pub struct Poll {
    pub id: i32,
    pub desc: String,
    pub close_time: Option<NaiveDateTime>,
    pub open_time: NaiveDateTime,
    pub closed: bool,
    pub vote_algorithm: i16,
    pub open_registration: bool,
    pub auto_refill: bool,
    /// id of the creating user (`polls.creator_id`)
    pub creator_id: i64,
    pub max_voters: i32,
    /// registered voters, including deleted ones
    pub num_voters: i32,
    /// registered votes
    pub num_votes: i32,
    pub deleted_voters: i32,
}

impl Poll {
    /// `database.py::Polls.num_active_voters`
    pub fn num_active_voters(&self) -> i32 {
        self.num_voters - self.deleted_voters
    }
}

/// `Polls.build_from_fields(...)` — the bot always supplies every
/// field; the counters default to 0 in the schema.
#[derive(diesel::Insertable)]
#[diesel(table_name = crate::schema::polls, check_for_backend(Mysql))]
#[derive(Debug, Clone)]
pub struct NewPoll {
    pub desc: String,
    pub close_time: Option<NaiveDateTime>,
    pub open_time: NaiveDateTime,
    pub closed: bool,
    /// see `Polls.voting_algorithm`; 0 = sequential elimination
    pub vote_algorithm: i16,
    pub open_registration: bool,
    pub auto_refill: bool,
    pub creator_id: i64,
    pub max_voters: i32,
}

impl NewPoll {
    /// `Polls.create(desc, creator, max_voters, close_time, open_time,
    /// vote_algorithm, open_registration)`
    pub fn new(
        desc: impl Into<String>,
        creator_id: i64,
        open_time: NaiveDateTime,
        close_time: NaiveDateTime,
        vote_algorithm: i16,
        open_registration: bool,
        max_voters: i32,
        auto_refill: bool,
    ) -> Self {
        Self {
            desc: desc.into(),
            close_time: Some(close_time),
            open_time,
            closed: false,
            vote_algorithm,
            open_registration,
            auto_refill,
            creator_id,
            max_voters,
        }
    }
}

/// `Polls.read_poll_metadata(poll_id)`
/// — `(poll_id, desc, close_time, open_time, closed, num_active_voters,
/// max_voters)`
#[derive(Debug, Clone, PartialEq)]
pub struct PollMetadata {
    pub poll_id: i32,
    pub desc: String,
    pub close_time: Option<NaiveDateTime>,
    pub open_time: NaiveDateTime,
    pub closed: bool,
    pub num_active_voters: i32,
    pub max_voters: i32,
}

/// `Polls` update set (only `Some` fields are written).
#[derive(Debug, Clone, Default)]
pub struct PollUpdate {
    pub desc: Option<String>,
    pub close_time: Option<Option<NaiveDateTime>>,
    pub closed: Option<bool>,
    pub vote_algorithm: Option<i16>,
    pub open_registration: Option<bool>,
    pub auto_refill: Option<bool>,
    pub max_voters: Option<i32>,
    pub num_voters: Option<i32>,
    pub num_votes: Option<i32>,
    pub deleted_voters: Option<i32>,
}

// ------------------------------------------------------- chatwhitelist ---

/// Row of the `chatwhitelist` table.
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(
    table_name = crate::schema::chatwhitelist,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, PartialEq)]
pub struct ChatWhitelist {
    pub id: i32,
    pub poll_id: i32,
    pub chat_id: i64,
    pub broadcasted: bool,
}

/// `ChatWhitelist.build_from_fields(poll_id=..., chat_id=...)`
/// (`broadcasted` defaults to False)
#[derive(diesel::Insertable)]
#[diesel(
    table_name = crate::schema::chatwhitelist,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, Copy)]
pub struct NewChatWhitelist {
    pub poll_id: i32,
    pub chat_id: i64,
}

// --------------------------------------------------- username whitelist ---

/// Row of the `usernamewhitelist` table.
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(
    table_name = crate::schema::usernamewhitelist,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, PartialEq)]
pub struct UsernameWhitelist {
    pub id: i32,
    pub username: String,
    pub poll_id: i32,
    pub user_id: Option<i64>,
}

/// `UsernameWhitelist.build_from_fields(username=..., poll_id=..., user_id=...)`
#[derive(diesel::Insertable)]
#[diesel(
    table_name = crate::schema::usernamewhitelist,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone)]
pub struct NewUsernameWhitelist {
    pub username: String,
    pub poll_id: i32,
    pub user_id: Option<i64>,
}

// ----------------------------------------------------------- polloptions ---

/// Row of the `polloptions` table.
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(
    table_name = crate::schema::polloptions,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, PartialEq)]
pub struct PollOption {
    pub id: i32,
    pub poll_id: i32,
    /// short label, e.g. `a` .. `p` (POLL_MAX_OPTIONS = 16, max 100 chars
    /// in the python layer)
    pub option_name: String,
    pub option_number: i32,
}

/// `PollOptions.build_from_fields(poll_id=..., option_name=..., option_number=...)`
#[derive(diesel::Insertable)]
#[diesel(
    table_name = crate::schema::polloptions,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone)]
pub struct NewPollOption {
    pub poll_id: i32,
    pub option_name: String,
    pub option_number: i32,
}

// ----------------------------------------------------------- pollvoters ---

/// Row of the `pollvoters` table.
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(
    table_name = crate::schema::pollvoters,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, PartialEq)]
pub struct PollVoter {
    pub id: i32,
    pub poll_id: i32,
    /// decoupled (NULL) when the owning user deletes their account;
    /// see [`crate::users::delete_account`]
    pub user_id: Option<i64>,
    pub voted: bool,
}

/// `PollVoters.build_from_fields(poll_id=..., user_id=...)` (`voted`
/// defaults to False)
#[derive(diesel::Insertable)]
#[diesel(
    table_name = crate::schema::pollvoters,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, Copy)]
pub struct NewPollVoter {
    pub poll_id: i32,
    pub user_id: Option<i64>,
}

// -------------------------------------------------------- voterrankings ---

/// Row of the `voterrankings` table.
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(
    table_name = crate::schema::voterrankings,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, PartialEq)]
pub struct VoteRanking {
    pub id: i32,
    pub poll_voter_id: i32,
    pub option_id: Option<i32>,
    /// `special_value` must be `< 0` (schema CHECK) and encodes
    /// `<abstain>` / `<withhold>` votes
    pub special_value: Option<i32>,
    pub ranking: i32,
}

/// `VoteRankings.kwargify(poll_voter_id, option_id, special_value, ranking)`
#[derive(diesel::Insertable)]
#[diesel(
    table_name = crate::schema::voterrankings,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, Copy)]
pub struct NewVoteRanking {
    pub poll_voter_id: i32,
    pub option_id: Option<i32>,
    pub special_value: Option<i32>,
    pub ranking: i32,
}

impl NewVoteRanking {
    /// Exactly one of `option_id` / `special_value(<0)` must be set
    /// (mirrors `VoteRankings.insert_many` invariants).
    pub fn new(
        poll_voter_id: i32,
        option_id: Option<i32>,
        special_value: Option<i32>,
        ranking: i32,
    ) -> Self {
        let has_option = option_id.is_some();
        let has_special = special_value.map(|v| v < 0).unwrap_or(false);
        if has_option ^ has_special {
            Self {
                poll_voter_id,
                option_id,
                special_value,
                ranking,
            }
        } else {
            panic!(
                "vote ranking must have exactly one of option_id / special_value (< 0)"
            )
        }
    }
}

// ---------------------------------------------------------- pollwinners ---

/// Row of the `pollwinners` table.
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(
    table_name = crate::schema::pollwinners,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, PartialEq)]
pub struct PollWinner {
    pub id: i32,
    pub poll_id: i32,
    /// winning option id (nullable in the schema — a poll can have no
    /// winner yet)
    pub option_id: Option<i32>,
}

/// `PollWinners.build_from_fields(poll_id=..., option_id=...)`
#[derive(diesel::Insertable)]
#[diesel(
    table_name = crate::schema::pollwinners,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, Copy)]
pub struct NewPollWinner {
    pub poll_id: i32,
    pub option_id: Option<i32>,
}

// ---------------------------------------------------------------- payments ---

/// Row of the `payments` table.
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(table_name = crate::schema::payments, check_for_backend(Mysql))]
#[derive(Debug, Clone, PartialEq)]
pub struct Payment {
    pub id: i32,
    pub user_id: i64,
    /// payment id assigned by the provider (Telegram/Stripe); `''`
    /// until the charge has happened
    pub telegram_payment_charge_id: String,
    pub amount: i32,
    pub paid: bool,
    pub processed: bool,
    pub invoice_payload: String,
    pub created_at: NaiveDateTime,
    pub refunded_at: Option<NaiveDateTime>,
    pub refund_amount: i32,
}

/// insert payload for `payments` (only NOT-NULL-by-construction fields;
/// `paid`/`processed` default to False, `created_at` to now())
#[derive(Debug, Clone)]
pub struct NewPayment {
    pub user_id: i64,
    pub telegram_payment_charge_id: Option<String>,
    pub amount: i32,
    pub invoice_payload: Option<String>,
}

impl NewPayment {
    pub fn new(user_id: i64, amount: i32) -> Self {
        Self {
            user_id,
            telegram_payment_charge_id: None,
            amount,
            invoice_payload: None,
        }
    }
}

/// `Payments` partial update.
#[derive(Debug, Clone, Default)]
pub struct PaymentUpdate {
    pub telegram_payment_charge_id: Option<String>,
    pub paid: Option<bool>,
    pub processed: Option<bool>,
    pub invoice_payload: Option<String>,
    pub refunded_at: Option<Option<NaiveDateTime>>,
    pub refund_amount: Option<i32>,
}

// ------------------------------------------------------- supporttickets ---

/// Row of the `supporttickets` table.
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(table_name = crate::schema::supporttickets, check_for_backend(Mysql))]
#[derive(Debug, Clone, PartialEq)]
pub struct SupportTicket {
    pub id: i64,
    pub info: String,
    pub is_payment_support: bool,
    pub resolved: bool,
}

/// `SupportTickets.kwargify(info=..., is_payment_support=...)`
/// (`resolved` defaults to False)
#[derive(diesel::Insertable)]
#[diesel(table_name = crate::schema::supporttickets, check_for_backend(Mysql))]
#[derive(Debug, Clone)]
pub struct NewSupportTicket {
    pub info: String,
    pub is_payment_support: bool,
}

// ------------------------------------------------- callback context state ---

/// Row of the `callbackcontextstate` table.
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(
    table_name = crate::schema::callbackcontextstate,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, PartialEq)]
pub struct CallbackContextStateRow {
    pub id: i64,
    pub user_id: i64,
    pub chat_id: i64,
    pub context_type: String,
    pub state: String,
    pub last_updated_at: NaiveDateTime,
}

/// insert payload for `callbackcontextstate`
#[derive(diesel::Insertable)]
#[diesel(
    table_name = crate::schema::callbackcontextstate,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone)]
pub struct NewCallbackContextState {
    pub user_id: i64,
    pub chat_id: i64,
    pub context_type: String,
    pub state: String,
    pub last_updated_at: NaiveDateTime,
}

// ------------------------------------------------- message context state ---

/// Row of the `messagecontextstate` table.
#[derive(diesel::Queryable, diesel::AsChangeset)]
#[diesel(
    table_name = crate::schema::messagecontextstate,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone, PartialEq)]
pub struct MessageContextStateRow {
    pub id: i64,
    pub user_id: i64,
    pub message_id: i64,
    pub context_type: String,
    pub state: String,
    pub last_updated_at: NaiveDateTime,
}

/// insert payload for `messagecontextstate`
#[derive(diesel::Insertable)]
#[diesel(
    table_name = crate::schema::messagecontextstate,
    check_for_backend(Mysql)
)]
#[derive(Debug, Clone)]
pub struct NewMessageContextState {
    pub user_id: i64,
    pub message_id: i64,
    pub context_type: String,
    pub state: String,
    pub last_updated_at: NaiveDateTime,
}
