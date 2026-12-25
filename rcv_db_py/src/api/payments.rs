//! Payments and support tickets (`payments.rs` in `rcv_db`).

use pyo3::prelude::*;
use pyo3_stub_gen::define_stub_info_gatherer;
use pyo3_stub_gen::derive::gen_stub_pyfunction;
use pyo3::types::{PyDict, PyModule};

use rcv_db::models::{NewPayment, NewSupportTicket, PaymentUpdate};
use rcv_db::payments;

use crate::rows::{Payment, SupportTicket};
use crate::{check_keys, get_opt, get_tri, with_conn};

/// Create an unpaid payment. Pass the charge id + payload when known, so no
/// empty strings are stored.
#[gen_stub_pyfunction]
#[pyfunction]
#[pyo3(signature = (user_id, amount, telegram_payment_charge_id="", invoice_payload=""))]
pub fn payment_create(
    py: Python<'_>,
    user_id: i64,
    amount: i32,
    telegram_payment_charge_id: &str,
    invoice_payload: &str,
) -> PyResult<Payment> {
    let new = NewPayment::new_with_charge(
        user_id,
        amount,
        telegram_payment_charge_id,
        invoice_payload,
    );
    with_conn(py, move |c| payments::create(c, &new)).map(|p| Payment::from(&p))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn payment_get(py: Python<'_>, payment_id: i32) -> PyResult<Payment> {
    with_conn(py, move |c| payments::get(c, payment_id)).map(|p| Payment::from(&p))
}

/// `Payments.build_from_fields(telegram_payment_charge_id=...).safe_get()`
#[gen_stub_pyfunction]
#[pyfunction]
pub fn payment_get_by_charge_id(py: Python<'_>, charge_id: &str) -> PyResult<Payment> {
    let charge_id = charge_id.to_string();
    with_conn(py, move |c| payments::get_by_charge_id(c, &charge_id))
        .map(|p| Payment::from(&p))
}

#[gen_stub_pyfunction]
#[pyfunction]
#[pyo3(signature = (payment_id, **kwargs))]
pub fn payment_update(
    py: Python<'_>,
    payment_id: i32,
    kwargs: Option<&Bound<'_, PyDict>>,
) -> PyResult<Payment> {
    check_keys(
        kwargs,
        &[
            "telegram_payment_charge_id",
            "amount",
            "paid",
            "processed",
            "invoice_payload",
            "refunded_at",
            "refund_amount",
        ],
    )?;
    let update = PaymentUpdate {
        telegram_payment_charge_id: get_opt(kwargs, "telegram_payment_charge_id")?,
        amount: get_opt(kwargs, "amount")?,
        paid: get_opt(kwargs, "paid")?,
        processed: get_opt(kwargs, "processed")?,
        invoice_payload: get_opt(kwargs, "invoice_payload")?,
        refunded_at: get_tri(kwargs, "refunded_at")?,
        refund_amount: get_opt(kwargs, "refund_amount")?,
    };
    with_conn(py, move |c| payments::update(c, payment_id, &update))
        .map(|p| Payment::from(&p))
}

/// Raise a poll's voter limit and mark the receipt processed, atomically.
/// Returns `(initial_max_voters, new_max_voters, receipt)`.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn payment_apply_voter_increase(
    py: Python<'_>,
    poll_id: i32,
    payment_id: i32,
    voters_increase: i32,
) -> PyResult<(i32, i32, Payment)> {
    with_conn(py, move |c| {
        payments::apply_voter_increase(c, poll_id, payment_id, voters_increase)
    })
    .map(|res| (res.initial_max_voters, res.new_max_voters, Payment::from(&res.receipt)))
}

/// Drop unrefunded payments older than `2 x RECEIPT_VALIDITY_BACKLOG`.
#[gen_stub_pyfunction]
#[pyfunction]
pub fn payment_prune_expired(py: Python<'_>) -> PyResult<()> {
    with_conn(py, payments::prune_expired)
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn payment_list_by_user(py: Python<'_>, user_id: i64) -> PyResult<Vec<Payment>> {
    with_conn(py, move |c| payments::list_by_user(c, user_id))
        .map(|rows| rows.iter().map(Payment::from).collect())
}

#[gen_stub_pyfunction]
#[pyfunction]
#[pyo3(signature = (info, is_payment_support=false, resolved=false))]
pub fn support_ticket_create(
    py: Python<'_>,
    info: String,
    is_payment_support: bool,
    resolved: bool,
) -> PyResult<SupportTicket> {
    let new = NewSupportTicket {
        info,
        is_payment_support,
        resolved,
    };
    with_conn(py, move |c| payments::create_support_ticket(c, &new))
        .map(|t| SupportTicket::from(&t))
}

#[gen_stub_pyfunction]
#[pyfunction]
pub fn support_ticket_get(py: Python<'_>, ticket_id: i64) -> PyResult<SupportTicket> {
    with_conn(py, move |c| payments::get_support_ticket(c, ticket_id))
        .map(|t| SupportTicket::from(&t))
}

#[gen_stub_pyfunction]
#[pyfunction]
#[pyo3(signature = (resolved=None))]
pub fn support_ticket_list(
    py: Python<'_>,
    resolved: Option<bool>,
) -> PyResult<Vec<SupportTicket>> {
    with_conn(py, move |c| payments::list_support_tickets(c, resolved))
        .map(|rows| rows.iter().map(SupportTicket::from).collect())
}

pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(payment_create, m)?)?;
    m.add_function(wrap_pyfunction!(payment_get, m)?)?;
    m.add_function(wrap_pyfunction!(payment_get_by_charge_id, m)?)?;
    m.add_function(wrap_pyfunction!(payment_update, m)?)?;
    m.add_function(wrap_pyfunction!(payment_apply_voter_increase, m)?)?;
    m.add_function(wrap_pyfunction!(payment_prune_expired, m)?)?;
    m.add_function(wrap_pyfunction!(payment_list_by_user, m)?)?;
    m.add_function(wrap_pyfunction!(support_ticket_create, m)?)?;
    m.add_function(wrap_pyfunction!(support_ticket_get, m)?)?;
    m.add_function(wrap_pyfunction!(support_ticket_list, m)?)?;
    Ok(())
}

define_stub_info_gatherer!(stub_info);
