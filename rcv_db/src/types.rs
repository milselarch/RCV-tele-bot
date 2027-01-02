//! Enums ported from `database/subscription_tiers.py`,
//! `database/callback_context_state.py` and
//! `database/message_context_state.py`.

use std::fmt;

/// Error for context type strings stored in the database that the code
/// does not understand (peewee side raises `ValueError` in
/// `get_context_type`).
#[derive(Debug, thiserror::Error, Clone, PartialEq, Eq)]
#[error("unknown context type stored in database: {0:?}")]
pub struct UnknownContextType(pub String);

/// `database/subscription_tiers.py::SubscriptionTiers`
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
#[repr(i32)]
pub enum SubscriptionTiers {
    /// max_voters 20, max_polls 10
    Free = 0,
    /// max_voters 50, max_polls 20
    Tier1 = 1,
    /// max_voters 200, max_polls 40
    Tier2 = 2,
}

impl SubscriptionTiers {
    pub const fn max_voters(self) -> u32 {
        match self {
            Self::Free => 20,
            Self::Tier1 => 50,
            Self::Tier2 => 200,
        }
    }

    pub const fn max_polls(self) -> u32 {
        match self {
            Self::Free => 10,
            Self::Tier1 => 20,
            Self::Tier2 => 40,
        }
    }
}

/// Error raised by the python code (`ValueError`) for unknown tier values.
#[derive(Debug, thiserror::Error, Clone, Copy, PartialEq)]
#[error("unknown subscription tier value: {0}")]
pub struct SubscriptionTierError(pub i32);

impl TryFrom<i32> for SubscriptionTiers {
    type Error = SubscriptionTierError;

    fn try_from(value: i32) -> Result<Self, Self::Error> {
        match value {
            0 => Ok(Self::Free),
            1 => Ok(Self::Tier1),
            2 => Ok(Self::Tier2),
            other => Err(SubscriptionTierError(other)),
        }
    }
}

/// `database/callback_context_state.py::ChatContextStateTypes`
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ChatContextType {
    PollCreation,
    IncreaseMaxVoters,
    PaySupport,
    ClosePoll,
    EditPollTitle,
    Vote,
}

impl ChatContextType {
    /// Value stored in `callbackcontextstate.context_type`
    /// (the python enum's `.value` strings).
    pub const fn as_db_str(self) -> &'static str {
        match self {
            Self::PollCreation => "POLL_CREATION",
            Self::IncreaseMaxVoters => "INCREASE_MAX_VOTERS",
            Self::PaySupport => "PAY_SUPPORT",
            Self::ClosePoll => "CLOSE_POLL",
            Self::EditPollTitle => "EDIT_POLL_TITLE",
            Self::Vote => "VOTE",
        }
    }

    /// Inverse of [`Self::as_db_str`]; the python code raises `ValueError`
    /// on unknown values.
    pub fn from_db_str(s: &str) -> Result<Self, UnknownContextType> {
        match s {
            "POLL_CREATION" => Ok(Self::PollCreation),
            "INCREASE_MAX_VOTERS" => Ok(Self::IncreaseMaxVoters),
            "PAY_SUPPORT" => Ok(Self::PaySupport),
            "CLOSE_POLL" => Ok(Self::ClosePoll),
            "EDIT_POLL_TITLE" => Ok(Self::EditPollTitle),
            "VOTE" => Ok(Self::Vote),
            other => Err(UnknownContextType(other.to_string())),
        }
    }
}

impl fmt::Display for ChatContextType {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_db_str())
    }
}

/// `database/message_context_state.py::MessageContextStateTypes`
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MessageContextType {
    Vote,
}

impl MessageContextType {
    pub const fn as_db_str(self) -> &'static str {
        match self {
            Self::Vote => "VOTE",
        }
    }

    pub fn from_db_str(s: &str) -> Result<Self, UnknownContextType> {
        match s {
            "VOTE" => Ok(Self::Vote),
            other => Err(UnknownContextType(other.to_string())),
        }
    }
}

impl fmt::Display for MessageContextType {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_db_str())
    }
}
