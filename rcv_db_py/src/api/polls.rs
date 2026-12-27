//! `Polls` equivalents (`database/database.py`).

use chrono::NaiveDateTime;
use pyo3::prelude::*;
use pyo3_stub_gen::define_stub_info_gatherer;
use pyo3_stub_gen::derive::{gen_stub_pyclass, gen_stub_pymethods};

use rcv_db::models::{NewPoll, PollUpdate as PollUpdateFields};
use rcv_db::polls;

use crate::rows::{Poll, PollMetadata};
use crate::{Db, with_conn};

/// Partial update for one poll: a `None` field leaves that column alone.
///
/// A typed argument rather than `**kwargs`, so the stub lists the column names
/// and mypy checks the call sites (`database/api/polls.py::poll_update`).
#[gen_stub_pyclass]
#[pyclass(module = "rcv_db_py", frozen)]
#[derive(Clone)]
pub struct PollUpdate {
    desc: Option<String>,
    close_time: Option<NaiveDateTime>,
    closed: Option<bool>,
    vote_algorithm: Option<i16>,
    open_registration: Option<bool>,
    auto_refill: Option<bool>,
    max_voters: Option<i32>,
    num_voters: Option<i32>,
    num_votes: Option<i32>,
    deleted_voters: Option<i32>,
}

#[gen_stub_pymethods]
#[pymethods]
impl PollUpdate {
    #[new]
    #[pyo3(signature = (desc=None, close_time=None, closed=None, vote_algorithm=None, open_registration=None, auto_refill=None, max_voters=None, num_voters=None, num_votes=None, deleted_voters=None))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        desc: Option<String>,
        close_time: Option<NaiveDateTime>,
        closed: Option<bool>,
        vote_algorithm: Option<i16>,
        open_registration: Option<bool>,
        auto_refill: Option<bool>,
        max_voters: Option<i32>,
        num_voters: Option<i32>,
        num_votes: Option<i32>,
        deleted_voters: Option<i32>,
    ) -> Self {
        PollUpdate {
            desc,
            close_time,
            closed,
            vote_algorithm,
            open_registration,
            auto_refill,
            max_voters,
            num_voters,
            num_votes,
            deleted_voters,
        }
    }
}

#[gen_stub_pymethods]
#[pymethods]
impl Db {
    /// Create a poll. `closed` starts at false; counters start at 0 unless
    /// `num_voters` is given (poll creation pre-enrols its whitelisted voters).
    #[staticmethod]
    #[pyo3(signature = (desc, creator_id, open_time, close_time, vote_algorithm=0, open_registration=false, max_voters=10, auto_refill=false, num_voters=0))]
    pub fn polls_create(
        py: Python<'_>,
        desc: String,
        creator_id: i64,
        open_time: NaiveDateTime,
        close_time: NaiveDateTime,
        vote_algorithm: i16,
        open_registration: bool,
        max_voters: i32,
        auto_refill: bool,
        num_voters: i32,
    ) -> PyResult<Poll> {
        let mut new = NewPoll::new(desc, creator_id, open_time, close_time)
            .with_num_voters(num_voters);
        new.vote_algorithm = vote_algorithm;
        new.open_registration = open_registration;
        new.max_voters = max_voters;
        new.auto_refill = auto_refill;
        with_conn(py, move |c| polls::create(c, &new)).map(|p| Poll::from(&p))
    }

    /// Create many polls in one statement. Each tuple is
    /// `(desc, creator_id, open_time, close_time, vote_algorithm,
    ///   open_registration, max_voters, auto_refill)`.
    #[staticmethod]
    pub fn polls_create_many(
        py: Python<'_>,
        rows: Vec<(
            String,
            i64,
            NaiveDateTime,
            NaiveDateTime,
            i16,
            bool,
            i32,
            bool,
        )>,
    ) -> PyResult<usize> {
        let polls: Vec<NewPoll> = rows
            .into_iter()
            .map(
                |(desc, creator_id, open_time, close_time, algo, open_reg, max_v, auto)| {
                    let mut p = NewPoll::new(desc, creator_id, open_time, close_time);
                    p.vote_algorithm = algo;
                    p.open_registration = open_reg;
                    p.max_voters = max_v;
                    p.auto_refill = auto;
                    p
                },
            )
            .collect();
        with_conn(py, move |c| polls::create_many(c, &polls))
    }

    #[staticmethod]
    pub fn polls_get(py: Python<'_>, poll_id: i32) -> PyResult<Poll> {
        with_conn(py, move |c| polls::get(c, poll_id)).map(|p| Poll::from(&p))
    }

    /// `Polls.get_or_none(...)`: `None` instead of `NotFound`.
    #[staticmethod]
    pub fn polls_get_or_none(py: Python<'_>, poll_id: i32) -> PyResult<Option<Poll>> {
        match with_conn(py, move |c| polls::get(c, poll_id)) {
            Ok(p) => Ok(Some(Poll::from(&p))),
            Err(e) if e.is_instance_of::<crate::NotFound>(py) => Ok(None),
            Err(e) => Err(e),
        }
    }

    #[staticmethod]
    pub fn polls_get_is_closed(py: Python<'_>, poll_id: i32) -> PyResult<bool> {
        with_conn(py, move |c| polls::get_is_closed(c, poll_id))
    }

    #[staticmethod]
    pub fn polls_get_as_creator(
        py: Python<'_>,
        poll_id: i32,
        user_id: i64,
    ) -> PyResult<Poll> {
        with_conn(py, move |c| polls::get_as_creator(c, poll_id, user_id)).map(|p| Poll::from(&p))
    }

    #[staticmethod]
    pub fn polls_read_poll_metadata(py: Python<'_>, poll_id: i32) -> PyResult<PollMetadata> {
        with_conn(py, move |c| polls::read_poll_metadata(c, poll_id))
            .map(|m| PollMetadata::from(&m))
    }

    #[staticmethod]
    pub fn polls_owned_polls(py: Python<'_>, user_id: i64) -> PyResult<Vec<Poll>> {
        with_conn(py, move |c| polls::owned_polls(c, user_id))
            .map(|rows| rows.iter().map(Poll::from).collect())
    }

    #[staticmethod]
    pub fn polls_count_polls_created(py: Python<'_>, user_id: i64) -> PyResult<i64> {
        with_conn(py, move |c| polls::count_polls_created(c, user_id))
    }

    /// Partial update; `None` fields leave their column untouched.
    #[staticmethod]
    pub fn polls_update(
        py: Python<'_>,
        poll_id: i32,
        update: PollUpdate,
    ) -> PyResult<Poll> {
        // `polls::update` answers an all-`None` changeset as a read, so no
        // "did the caller actually change anything" check is needed here.
        let fields = PollUpdateFields {
            desc: update.desc,
            close_time: update.close_time,
            closed: update.closed,
            vote_algorithm: update.vote_algorithm,
            open_registration: update.open_registration,
            auto_refill: update.auto_refill,
            max_voters: update.max_voters,
            num_voters: update.num_voters,
            num_votes: update.num_votes,
            deleted_voters: update.deleted_voters,
        };
        with_conn(py, move |c| polls::update(c, poll_id, &fields)).map(|p| Poll::from(&p))
    }

    /// Flip only `polls.closed`; does not touch the recorded winner.
    #[staticmethod]
    pub fn polls_set_closed(
        py: Python<'_>,
        poll_id: i32,
        closed: bool,
    ) -> PyResult<Poll> {
        with_conn(py, move |c| polls::set_closed(c, poll_id, closed)).map(|p| Poll::from(&p))
    }

    /// Close/reopen **and** discard the cached winner, atomically
    /// (`bot.py::_set_poll_status`).
    #[staticmethod]
    pub fn polls_set_poll_status(py: Python<'_>, poll_id: i32, closed: bool) -> PyResult<Poll> {
        with_conn(py, move |c| polls::set_poll_status(c, poll_id, closed))
            .map(|p| Poll::from(&p))
    }

    #[staticmethod]
    pub fn polls_bump_num_voters(py: Python<'_>, poll_id: i32) -> PyResult<()> {
        with_conn(py, move |c| polls::bump_num_voters(c, poll_id))
    }

    #[staticmethod]
    pub fn polls_bump_num_votes(py: Python<'_>, poll_id: i32) -> PyResult<()> {
        with_conn(py, move |c| polls::bump_num_votes(c, poll_id))
    }

    #[staticmethod]
    pub fn polls_bump_deleted_voters(py: Python<'_>, poll_id: i32) -> PyResult<()> {
        with_conn(py, move |c| polls::bump_deleted_voters(c, poll_id))
    }

    /// Ownership-checked delete (`polls::delete_owned`), returns rows affected.
    #[staticmethod]
    pub fn polls_delete_owned(py: Python<'_>, poll_id: i32, creator_id: i64) -> PyResult<usize> {
        with_conn(py, move |c| polls::delete_owned(c, poll_id, creator_id))
    }

    /// Admin delete, **no** ownership check. Authorise before calling.
    #[staticmethod]
    pub fn polls_delete(py: Python<'_>, poll_id: i32) -> PyResult<usize> {
        with_conn(py, move |c| polls::delete(c, poll_id))
    }
}


define_stub_info_gatherer!(stub_info);
