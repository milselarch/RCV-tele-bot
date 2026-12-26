//! Immutable row types handed back to python.
//!
//! The python side never sees a live ORM object: every call returns a fresh,
//! read-only snapshot, which is what keeps the async handlers free of lazy
//! loading / stale-cache surprises.

use pyo3::prelude::*;
use pyo3_stub_gen::define_stub_info_gatherer;
use pyo3_stub_gen::derive::{gen_stub_pyclass, gen_stub_pymethods};

use rcv_db::models as m;
use rcv_db::vote_rows;

/// Generate an immutable pyclass mirroring a `rcv_db` row struct.
macro_rules! row {
    ($(#[$meta:meta])* $name:ident <= $src:ty { $($field:ident : $ty:ty),* $(,)? }
     $(, extra { $($extra:tt)* })?) => {
        $(#[$meta])*
        #[gen_stub_pyclass]
        #[pyclass(frozen, get_all, module = "rcv_db_py")]
        #[derive(Clone, Debug, PartialEq)]
        pub struct $name {
            $(pub $field: $ty,)*
        }

        #[gen_stub_pymethods]
        #[pymethods]
        impl $name {
            fn __repr__(&self) -> String {
                format!("{self:?}")
            }

            /// Equality with any object: `False` for a different type.
            fn __eq__(&self, other: &Bound<'_, PyAny>) -> bool {
                other.extract::<PyRef<'_, Self>>()
                    .map(|other| self == &*other)
                    .unwrap_or(false)
            }

            $($($extra)*)?
        }

        impl From<&$src> for $name {
            fn from(src: &$src) -> Self {
                Self { $($field: src.$field.clone(),)* }
            }
        }
    };
}

row! {
    /// `users` row.
    User <= m::User {
        id: i64,
        tele_id: i64,
        username: Option<String>,
        credits: i32,
        subscription_tier: i32,
        deleted_at: Option<chrono::NaiveDateTime>,
    },
    extra {
        /// python `Users.is_deleted`.
        fn is_deleted(&self) -> bool {
            self.deleted_at.is_some()
        }
    }
}

row! {
    /// `polls` row.
    Poll <= m::Poll {
        id: i32,
        desc: String,
        close_time: chrono::NaiveDateTime,
        open_time: chrono::NaiveDateTime,
        closed: bool,
        open_registration: bool,
        auto_refill: bool,
        creator_id: i64,
        max_voters: i32,
        num_voters: i32,
        num_votes: i32,
        deleted_voters: i32,
        vote_algorithm: i16,
    },
    extra {
        /// `num_voters - deleted_voters` (python `PollMetadata.num_active_voters`).
        fn num_active_voters(&self) -> i32 {
            self.num_voters - self.deleted_voters
        }
    }
}

row! {
    /// Read-only poll summary used by the tally / status messages.
    PollMetadata <= m::PollMetadata {
        id: i32,
        question: String,
        num_voters: i32,
        num_deleted: i32,
        num_active_voters: i32,
        num_votes: i32,
        max_voters: i32,
        open_registration: bool,
        closed: bool,
        close_time: chrono::NaiveDateTime,
        open_time: chrono::NaiveDateTime,
    }
}

row! {
    /// `polloptions` row.
    PollOption <= m::PollOption {
        id: i32,
        poll_id: i32,
        option_name: String,
        option_number: i32,
    }
}

row! {
    /// `pollvoters` row.
    PollVoter <= m::PollVoter {
        id: i32,
        poll_id: i32,
        user_id: Option<i64>,
        voted: bool,
    }
}

row! {
    /// `voterankings` row.
    VoteRanking <= m::VoteRanking {
        id: i32,
        poll_voter_id: i32,
        option_id: Option<i32>,
        special_value: Option<i32>,
        ranking: i32,
    }
}

row! {
    /// `pollwinners` row (`option_id = None` means "tie").
    PollWinner <= m::PollWinner {
        id: i32,
        poll_id: i32,
        option_id: Option<i32>,
    }
}

row! {
    /// `chatwhitelist` row.
    ChatWhitelist <= m::ChatWhitelist {
        id: i32,
        poll_id: i32,
        chat_id: i64,
        broadcasted: bool,
    }
}

row! {
    /// `usernamewhitelist` row (`user_id = None` means "unclaimed").
    UsernameWhitelist <= m::UsernameWhitelist {
        id: i32,
        username: String,
        poll_id: i32,
        user_id: Option<i64>,
    }
}

row! {
    /// `payments` row.
    Payment <= m::Payment {
        id: i32,
        user_id: i64,
        telegram_payment_charge_id: String,
        amount: i32,
        paid: bool,
        processed: bool,
        invoice_payload: String,
        created_at: chrono::NaiveDateTime,
        refunded_at: Option<chrono::NaiveDateTime>,
        refund_amount: i32,
    }
}

row! {
    /// `supporttickets` row.
    SupportTicket <= m::SupportTicket {
        id: i64,
        info: String,
        is_payment_support: bool,
        resolved: bool,
    }
}

row! {
    /// `callbackcontextstate` row.
    CallbackContextState <= m::CallbackContextStateRow {
        id: i64,
        user_id: i64,
        chat_id: i64,
        context_type: String,
        state: String,
        last_updated_at: chrono::NaiveDateTime,
    }
}

row! {
    /// `messagecontextstate` row.
    MessageContextState <= m::MessageContextStateRow {
        id: i64,
        user_id: i64,
        message_id: i64,
        context_type: String,
        state: String,
        last_updated_at: chrono::NaiveDateTime,
    }
}

/// A `pollvoters` row joined with the linked `users` row (if any).
#[gen_stub_pyclass]
#[pyclass(frozen, get_all, module = "rcv_db_py")]
#[derive(Clone, Debug, PartialEq)]
pub struct VoterWithUser {
    pub voter: PollVoter,
    pub user: Option<User>,
}

#[gen_stub_pymethods]
#[pymethods]
impl VoterWithUser {
    fn __repr__(&self) -> String {
        format!("{self:?}")
    }

    /// Equality with any object: `False` for a different type.
    fn __eq__(&self, other: &Bound<'_, PyAny>) -> bool {
        other.extract::<PyRef<'_, Self>>()
            .map(|other| self == &*other)
            .unwrap_or(false)
    }
}

impl From<&vote_rows::VoterWithUser> for VoterWithUser {
    fn from(src: &vote_rows::VoterWithUser) -> Self {
        Self {
            voter: PollVoter::from(&src.voter),
            user: src.user.as_ref().map(User::from),
        }
    }
}

define_stub_info_gatherer!(stub_info);
