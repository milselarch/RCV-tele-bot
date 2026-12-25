//! PollOptions / PollVoters / VoteRankings / PollWinners
//! (`vote_rows.rs` in `rcv_db`).

use pyo3::prelude::*;
use pyo3_stub_gen::define_stub_info_gatherer;
use pyo3_stub_gen::derive::gen_stub_pyfunction;
use pyo3::types::PyModule;

use rcv_db::models::{NewPollOption, NewVoteRanking};
use rcv_db::vote_rows;

use crate::rows::{PollOption, PollVoter, PollWinner, VoteRanking, VoterWithUser};
use crate::with_conn;

#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_options_for_poll(py: Python<'_>, poll_id: i32) -> PyResult<Vec<PollOption>> {
    with_conn(py, move |c| vote_rows::options_for_poll(c, poll_id))
        .map(|rows| rows.iter().map(PollOption::from).collect())
}

/// `rows` is a list of `(option_name, option_number)`.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_options_batch_insert(
    py: Python<'_>,
    poll_id: i32,
    rows: Vec<(String, i32)>,
) -> PyResult<usize> {
    let options: Vec<NewPollOption> = rows
        .into_iter()
        .map(|(option_name, option_number)| NewPollOption {
            poll_id,
            option_name,
            option_number,
        })
        .collect();
    with_conn(py, move |c| vote_rows::options_batch_insert(c, &options))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_option_get(py: Python<'_>, option_id: i32) -> PyResult<PollOption> {
    with_conn(py, move |c| vote_rows::option_get(c, option_id)).map(|o| PollOption::from(&o))
}

/// `PollVoters.get_or_create(poll, user)` -> `(row, created)`.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_voter_get_or_create(
    py: Python<'_>,
    poll_id: i32,
    user_id: i64,
) -> PyResult<(PollVoter, bool)> {
    with_conn(py, move |c| vote_rows::poll_voter_get_or_create(c, poll_id, user_id))
        .map(|(v, created)| (PollVoter::from(&v), created))
}

/// Register a voter under the poll's `max_voters` limit (one transaction).
/// Raises `NotFound` if the poll is gone and `VoterLimitReached` if the new
/// registration was rolled back.
#[gen_stub_pyfunction]
#[pyfunction]
#[pyo3(signature = (poll_id, user_id, ignore_voter_limit=false, from_whitelist=false))]
pub fn poll_voter_register(
    py: Python<'_>,
    poll_id: i32,
    user_id: i64,
    ignore_voter_limit: bool,
    from_whitelist: bool,
) -> PyResult<(PollVoter, bool)> {
    with_conn(py, move |c| {
        vote_rows::register_voter(
            c, poll_id, user_id, ignore_voter_limit, from_whitelist,
        )
    })
    .map(|(v, created)| (PollVoter::from(&v), created))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_voter_get(
    py: Python<'_>,
    poll_id: i32,
    user_id: i64,
) -> PyResult<Option<PollVoter>> {
    with_conn(py, move |c| vote_rows::poll_voter_get(c, poll_id, user_id))
        .map(|o| o.as_ref().map(PollVoter::from))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_voters_for_poll(py: Python<'_>, poll_id: i32) -> PyResult<Vec<PollVoter>> {
    with_conn(py, move |c| vote_rows::voters_for_poll(c, poll_id))
        .map(|rows| rows.iter().map(PollVoter::from).collect())
}

/// Voters plus their account (for the voters list / username display).
#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_voters_with_users(py: Python<'_>, poll_id: i32) -> PyResult<Vec<VoterWithUser>> {
    with_conn(py, move |c| vote_rows::voters_with_users_for_poll(c, poll_id))
        .map(|rows| rows.iter().map(VoterWithUser::from).collect())
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_voter_mark_voted(py: Python<'_>, poll_voter_id: i32) -> PyResult<()> {
    with_conn(py, move |c| vote_rows::mark_voted(c, poll_voter_id))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_voters_batch_insert(
    py: Python<'_>,
    poll_id: i32,
    user_ids: Vec<i64>,
) -> PyResult<usize> {
    with_conn(py, move |c| vote_rows::voters_batch_insert(c, poll_id, &user_ids))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn has_voted(py: Python<'_>, poll_id: i32, user_id: i64) -> PyResult<bool> {
    with_conn(py, move |c| vote_rows::has_voted(c, poll_id, user_id))
}

/// Replace a voter's rankings. `rows` is a list of
/// `(option_id, special_value, ranking)` — exactly one of the first two must
/// be set per row (`special_value` is `-1` abstain / `-2` withhold).
#[gen_stub_pyfunction]
#[pyfunction]
pub fn vote_rankings_replace(
    py: Python<'_>,
    poll_voter_id: i32,
    rows: Vec<(Option<i32>, Option<i32>, i32)>,
) -> PyResult<usize> {
    let mut new_rows = Vec::with_capacity(rows.len());
    for (option_id, special_value, ranking) in rows {
        new_rows.push(
            NewVoteRanking::new(poll_voter_id, option_id, special_value, ranking)
                .map_err(crate::to_pyerr)?,
        );
    }
    with_conn(py, move |c| {
        let deleted = vote_rows::clear_rankings_for_poll_voter(c, poll_voter_id)?;
        let inserted = vote_rows::insert_rankings(c, &new_rows)?;
        Ok(deleted + inserted)
    })
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn vote_rankings_clear(py: Python<'_>, poll_voter_id: i32) -> PyResult<usize> {
    with_conn(py, move |c| vote_rows::clear_rankings_for_poll_voter(c, poll_voter_id))
}

/// All rankings for a poll, ordered by `(poll_voter_id, ranking)` — the order
/// the tally requires.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn vote_rankings_for_poll(py: Python<'_>, poll_id: i32) -> PyResult<Vec<VoteRanking>> {
    with_conn(py, move |c| vote_rows::rankings_for_poll(c, poll_id))
        .map(|rows| rows.iter().map(VoteRanking::from).collect())
}

/// The whole atomic vote-cast transaction. Returns `is_first_vote`.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn cast_vote(
    py: Python<'_>,
    poll_id: i32,
    poll_voter_id: i32,
    rows: Vec<(Option<i32>, Option<i32>, i32)>,
) -> PyResult<bool> {
    let mut new_rows = Vec::with_capacity(rows.len());
    for (option_id, special_value, ranking) in rows {
        new_rows.push(
            NewVoteRanking::new(poll_voter_id, option_id, special_value, ranking)
                .map_err(crate::to_pyerr)?,
        );
    }
    with_conn(py, move |c| vote_rows::cast_vote(c, poll_id, poll_voter_id, &new_rows))
}

/// Store the tally result. `option_id=None` records a tie.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_winner_save(
    py: Python<'_>,
    poll_id: i32,
    option_id: Option<i32>,
) -> PyResult<PollWinner> {
    with_conn(py, move |c| vote_rows::save_poll_winner(c, poll_id, option_id))
        .map(|w| PollWinner::from(&w))
}

/// `Err(NotFound)` if no winner row exists, `None` if the row records a tie.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_winner_read_id(py: Python<'_>, poll_id: i32) -> PyResult<Option<i32>> {
    with_conn(py, move |c| vote_rows::read_poll_winner_id(c, poll_id))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn poll_winner_delete(py: Python<'_>, poll_id: i32) -> PyResult<usize> {
    with_conn(py, move |c| vote_rows::delete_winner_for_poll(c, poll_id))
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(poll_options_for_poll, m)?)?;
    m.add_function(wrap_pyfunction!(poll_options_batch_insert, m)?)?;
    m.add_function(wrap_pyfunction!(poll_option_get, m)?)?;
    m.add_function(wrap_pyfunction!(poll_voter_get_or_create, m)?)?;
    m.add_function(wrap_pyfunction!(poll_voter_register, m)?)?;
    m.add_function(wrap_pyfunction!(poll_voter_get, m)?)?;
    m.add_function(wrap_pyfunction!(poll_voters_for_poll, m)?)?;
    m.add_function(wrap_pyfunction!(poll_voters_with_users, m)?)?;
    m.add_function(wrap_pyfunction!(poll_voter_mark_voted, m)?)?;
    m.add_function(wrap_pyfunction!(poll_voters_batch_insert, m)?)?;
    m.add_function(wrap_pyfunction!(has_voted, m)?)?;
    m.add_function(wrap_pyfunction!(vote_rankings_replace, m)?)?;
    m.add_function(wrap_pyfunction!(vote_rankings_clear, m)?)?;
    m.add_function(wrap_pyfunction!(vote_rankings_for_poll, m)?)?;
    m.add_function(wrap_pyfunction!(cast_vote, m)?)?;
    m.add_function(wrap_pyfunction!(poll_winner_save, m)?)?;
    m.add_function(wrap_pyfunction!(poll_winner_read_id, m)?)?;
    m.add_function(wrap_pyfunction!(poll_winner_delete, m)?)?;
    Ok(())
}

define_stub_info_gatherer!(stub_info);
