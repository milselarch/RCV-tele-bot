//! Registration of the row classes.

use pyo3::prelude::*;
use pyo3::types::PyModule;

use crate::rows;

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_class::<rows::User>()?;
    m.add_class::<rows::Poll>()?;
    m.add_class::<rows::PollMetadata>()?;
    m.add_class::<rows::PollOption>()?;
    m.add_class::<rows::PollVoter>()?;
    m.add_class::<rows::VoteRanking>()?;
    m.add_class::<rows::PollWinner>()?;
    m.add_class::<rows::ChatWhitelist>()?;
    m.add_class::<rows::UsernameWhitelist>()?;
    m.add_class::<rows::Payment>()?;
    m.add_class::<rows::SupportTicket>()?;
    m.add_class::<rows::CallbackContextState>()?;
    m.add_class::<rows::MessageContextState>()?;
    m.add_class::<rows::VoterWithUser>()?;
    Ok(())
}
