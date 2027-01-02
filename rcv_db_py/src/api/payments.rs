//! Payments and support tickets (`payments.rs` in `rcv_db`).

use chrono::NaiveDateTime;
use pyo3::prelude::*;
use pyo3_stub_gen::define_stub_info_gatherer;
use pyo3_stub_gen::derive::{gen_stub_pyclass, gen_stub_pymethods};

use rcv_db::models::{NewPayment, NewSupportTicket, PaymentUpdate as PaymentUpdateFields};
use rcv_db::payments;

use crate::rows::{Payment, SupportTicket};
use crate::{changeset, with_conn, Clearable, Db};

/// Partial update for one payment: an omitted or `None` field leaves that
/// column alone, `Clear()` sets a nullable one to SQL `NULL`.
///
/// A typed argument rather than `**kwargs`, so the stub lists the columns and
/// mypy checks the call sites (`database/api/payments.py::payment_update`).
#[gen_stub_pyclass]
#[pyclass(module = "rcv_db_py", frozen)]
#[derive(Clone)]
pub struct PaymentUpdate {
    telegram_payment_charge_id: Option<String>,
    amount: Option<i32>,
    paid: Option<bool>,
    processed: Option<bool>,
    invoice_payload: Option<String>,
    refunded_at: Option<Option<NaiveDateTime>>,
    refund_amount: Option<i32>,
}

#[gen_stub_pymethods]
#[pymethods]
impl PaymentUpdate {
    #[new]
    #[pyo3(signature = (telegram_payment_charge_id=None, amount=None, paid=None, processed=None, invoice_payload=None, refunded_at=None, refund_amount=None))]
    #[allow(clippy::too_many_arguments)]
    fn new(
        telegram_payment_charge_id: Option<String>,
        amount: Option<i32>,
        paid: Option<bool>,
        processed: Option<bool>,
        invoice_payload: Option<String>,
        refunded_at: Option<Clearable<NaiveDateTime>>,
        refund_amount: Option<i32>,
    ) -> Self {
        PaymentUpdate {
            telegram_payment_charge_id,
            amount,
            paid,
            processed,
            invoice_payload,
            refunded_at: changeset(refunded_at),
            refund_amount,
        }
    }
}

#[gen_stub_pymethods]
#[pymethods]
impl Db {
    /// Create an unpaid payment. Pass the charge id + payload when known, so no
    /// empty strings are stored.
    #[staticmethod]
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

    #[staticmethod]
    pub fn payment_get(py: Python<'_>, payment_id: i32) -> PyResult<Payment> {
        with_conn(py, move |c| payments::get(c, payment_id)).map(|p| Payment::from(&p))
    }

    /// `Payments.build_from_fields(telegram_payment_charge_id=...).safe_get()`
    #[staticmethod]
    pub fn payment_get_by_charge_id(py: Python<'_>, charge_id: &str) -> PyResult<Payment> {
        let charge_id = charge_id.to_string();
        with_conn(py, move |c| payments::get_by_charge_id(c, &charge_id))
            .map(|p| Payment::from(&p))
    }

    /// Partial update; an omitted (or `None`) field leaves that column alone.
    ///
    /// `refunded_at` is nullable: pass `Clear()` for it to set SQL `NULL`.
    #[staticmethod]
    pub fn payment_update(
        py: Python<'_>,
        payment_id: i32,
        update: PaymentUpdate,
    ) -> PyResult<Payment> {
        // `payments::update` answers an all-`None` changeset as a read, so no
        // "did the caller actually change anything" check is needed here.
        let fields = PaymentUpdateFields {
            telegram_payment_charge_id: update.telegram_payment_charge_id,
            amount: update.amount,
            paid: update.paid,
            processed: update.processed,
            invoice_payload: update.invoice_payload,
            refunded_at: update.refunded_at,
            refund_amount: update.refund_amount,
        };
        with_conn(py, move |c| payments::update(c, payment_id, &fields))
            .map(|p| Payment::from(&p))
    }

    /// Raise a poll's voter limit and mark the receipt processed, atomically.
    /// Returns `(initial_max_voters, new_max_voters, receipt)`.
    #[staticmethod]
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
    #[staticmethod]
    pub fn payment_prune_expired(py: Python<'_>) -> PyResult<()> {
        with_conn(py, payments::prune_expired)
    }

    #[staticmethod]
    pub fn payment_list_by_user(py: Python<'_>, user_id: i64) -> PyResult<Vec<Payment>> {
        with_conn(py, move |c| payments::list_by_user(c, user_id))
            .map(|rows| rows.iter().map(Payment::from).collect())
    }

    #[staticmethod]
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

    #[staticmethod]
    pub fn support_ticket_get(py: Python<'_>, ticket_id: i64) -> PyResult<SupportTicket> {
        with_conn(py, move |c| payments::get_support_ticket(c, ticket_id))
            .map(|t| SupportTicket::from(&t))
    }

    #[staticmethod]
    #[pyo3(signature = (resolved=None))]
    pub fn support_ticket_list(
        py: Python<'_>,
        resolved: Option<bool>,
    ) -> PyResult<Vec<SupportTicket>> {
        with_conn(py, move |c| payments::list_support_tickets(c, resolved))
            .map(|rows| rows.iter().map(SupportTicket::from).collect())
    }
}


define_stub_info_gatherer!(stub_info);
