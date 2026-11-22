//! `payments` + `supporttickets` tables — ports of
//! `database/payments.py` and the `SupportTickets` class in
//! `database/database.py`.

use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use crate::models::{NewPayment, NewSupportTicket, Payment, PaymentUpdate, SupportTicket};
use crate::schema::{payments as pay_tbl, supporttickets as st_tbl};
use crate::Result;
use chrono::NaiveDateTime;

// ------------------------------------------------------------------ payments --

/// `Payments.build_from_fields(user_id=..., telegram_payment_charge_id=...,
/// amount=..., invoice_payload=...).create()` — used in the payment
/// flow (payment_handlers) before the charge has settled.
pub fn create(conn: &mut MysqlConnection, new: &NewPayment) -> Result<Payment> {
    let charge_id = new.telegram_payment_charge_id.clone();
    let payload = new.invoice_payload.clone();
    // Capture once: `now()` is second-precision, and using one value for both
    // the INSERT and the returned struct guarantees they agree exactly.
    let created_at = crate::connection::now();
    diesel::insert_into(pay_tbl::table)
        .values((
            pay_tbl::user_id.eq(new.user_id),
            pay_tbl::telegram_payment_charge_id.eq(&charge_id),
            pay_tbl::amount.eq(new.amount),
            pay_tbl::invoice_payload.eq(&payload),
            // no DB-level defaults on `paid`/`processed` in the live
            // schema (peewee injected them client-side)
            pay_tbl::paid.eq(false),
            pay_tbl::processed.eq(false),
            pay_tbl::created_at.eq(created_at),
            pay_tbl::refunded_at.eq::<Option<NaiveDateTime>>(None),
            pay_tbl::refund_amount.eq(0),
        ))
        .execute(conn)?;

    let id = i32::try_from(last_insert_id(conn)?)
        .map_err(|_| crate::errors::DbError::Internal("id too large for i32".to_string()))?;
    Ok(Payment {
        id,
        user_id: new.user_id,
        telegram_payment_charge_id: charge_id,
        amount: new.amount,
        paid: false,
        processed: false,
        invoice_payload: payload,
        created_at,
        refunded_at: None,
        refund_amount: 0,
    })
}

/// `Payments.build_from_fields(payment_id=...).safe_get()`
pub fn get(conn: &mut MysqlConnection, payment_id: i32) -> Result<Payment> {
    crate::errors::not_found(
    pay_tbl::table
        .find(payment_id)
        .first::<Payment>(conn)
    )
}

/// `Payments.build_from_fields(payment_id=...).update(...)` (mark
/// paid/processed when a charge settles).
///
/// A **single** `UPDATE` statement: `PaymentUpdate` derives `AsChangeset`, so
/// `None` columns are omitted from the `SET` clause and the whole change is
/// atomic — there is no read-merge-write window and no possibility of a
/// half-applied update.
///
/// `refunded_at` uses the double-`Option` convention: `None` = leave alone,
/// `Some(None)` = set to `NULL`, `Some(Some(ts))` = set to `ts`.
pub fn update(
    conn: &mut MysqlConnection,
    payment_id: i32,
    update: &PaymentUpdate,
) -> Result<Payment> {
    // See `users::update`: no SET clause means no statement to build.
    if *update == PaymentUpdate::default() {
        return get(conn, payment_id);
    }
    let n = diesel::update(pay_tbl::table.find(payment_id))
        .set(update)
        .execute(conn)?;
    if n == 0 {
        return Err(crate::errors::DbError::NotFound);
    }
    get(conn, payment_id)
}

/// `Payments.prune_expired` — delete unpaid receipts older than
/// 2 * RECEIPT_VALIDITY_BACKLOG (48h).
pub fn prune_expired(conn: &mut MysqlConnection) -> Result<()> {
    use crate::constants::RECEIPT_VALIDITY_BACKLOG;
    let cutoff = crate::connection::now()
        .checked_sub_signed(RECEIPT_VALIDITY_BACKLOG * 2)
        .expect("cutoff within datetime range");
    diesel::delete(
        pay_tbl::table
            .filter(pay_tbl::created_at.lt(cutoff))
            .filter(pay_tbl::paid.eq(false)),
    )
    .execute(conn)?;
    Ok(())
}

/// `Payments.select().where(user_id == X).order_by(id)` (payment
/// listing for the user).
pub fn list_by_user(conn: &mut MysqlConnection, user_id: i64) -> Result<Vec<Payment>> {
    Ok(pay_tbl::table
        .filter(pay_tbl::user_id.eq(user_id))
        .order(pay_tbl::id.asc())
        .load::<Payment>(conn)?)
}

fn last_insert_id(conn: &mut MysqlConnection) -> Result<i64> {
    crate::sql::last_insert_id(conn)
}

// --------------------------------------------------------------- supporttickets --

/// `SupportTickets.kwargify(info=..., is_payment_support=...).create()`
/// (`resolved` defaults to False)
pub fn create_support_ticket(
    conn: &mut MysqlConnection,
    new: &NewSupportTicket,
) -> Result<SupportTicket> {
    diesel::insert_into(st_tbl::table)
        .values((
            st_tbl::info.eq(&new.info),
            st_tbl::is_payment_support.eq(new.is_payment_support),
            st_tbl::resolved.eq(new.resolved),
        ))
        .execute(conn)?;
    Ok(SupportTicket {
        id: last_insert_id(conn)?,
        info: new.info.clone(),
        is_payment_support: new.is_payment_support,
        resolved: new.resolved,
    })
}

/// `SupportTickets.get(ticket_id)`
pub fn get_support_ticket(conn: &mut MysqlConnection, id: i64) -> Result<SupportTicket> {
    crate::errors::not_found(
    st_tbl::table
        .find(id)
        .first::<SupportTicket>(conn)
    )
}

/// `SupportTickets.select().where(resolved == resolved)`
pub fn list_support_tickets(
    conn: &mut MysqlConnection,
    resolved: Option<bool>,
) -> Result<Vec<SupportTicket>> {
    match resolved {
        Some(r) => Ok(st_tbl::table
            .filter(st_tbl::resolved.eq(r))
            .order(st_tbl::id.asc())
            .load::<SupportTicket>(conn)?),
        None => Ok(st_tbl::table
            .order(st_tbl::id.asc())
            .load::<SupportTicket>(conn)?),
    }
}

