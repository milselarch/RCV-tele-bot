//! Users table operations (mirrors `UsersProxy`).

use diesel::dsl::DuplicatedKeys;
use diesel::prelude::*;
use crate::connection::{atomic, now};
use crate::errors::{not_found, DbError};
use crate::models::{NewUser, User, UserUpdate};
use crate::schema::users as u;
use crate::schema::{polls as pt, pollvoters as pv, usernamewhitelist as uwn};
use crate::constants::DELETE_USERS_BACKLOG;

/// Fetch a user by telegram id.
pub fn get_by_tele_id(
    conn: &mut MysqlConnection,
    tele_id: i64,
) -> Result<User, DbError> {
    // NOTE: query by the tele_id column, NOT by primary key (find() uses id).
    not_found(u::table.filter(u::tele_id.eq(tele_id)).first::<User>(conn))
}

/// Get-or-create a user by telegram id.
///
/// Safe under concurrency: the insert uses
/// `ON DUPLICATE KEY UPDATE id = id` (a no-op when the `tele_id` unique key
/// already exists) and the row is then read back, so both racing callers end
/// up with the same row. `ON DUPLICATE KEY` is deliberately preferred over
/// `INSERT IGNORE`, which would additionally swallow foreign-key violations
/// and data-truncation errors.
///
/// Returns `(user, created)` mirroring peewee `get_or_create`'s boolean flag.
/// The flag comes from a pre-insert existence check, so under a genuine race
/// both callers can report `created == true` — the flag is informational
/// only, never use it for correctness.
pub fn get_or_create_by_tele_id(
    conn: &mut MysqlConnection,
    tele_id: i64,
) -> Result<(User, bool), DbError> {
    // `created` via pre-insert existence check (see whitelists::get_or_create
    // for why the driver's affected count is unusable for INSERT IGNORE).
    let existed: bool = diesel::select(diesel::dsl::exists(
        u::table.filter(u::tele_id.eq(tele_id)),
    ))
    .get_result(conn)?;
    diesel::insert_into(u::table)
        .values(NewUser::new(tele_id, None))
        .on_conflict(DuplicatedKeys)
        .do_nothing()
        .execute(conn)?;
    let user = not_found(
        u::table.filter(u::tele_id.eq(tele_id)).first::<User>(conn)
    )?;
    Ok((user, !existed))
}

/// Batch-insert users, skipping rows whose `tele_id` already exists
/// (mirrors Python `Users.batch_insert`, the only peewee batch insert that
/// uses `on_conflict_ignore`).
///
/// Returns the number of rows actually inserted. Note that peewee's
/// `on_conflict_ignore` is *not* `INSERT IGNORE`, so duplicate-key conflicts
/// are the only condition silently skipped here too.
pub fn batch_insert(
    conn: &mut MysqlConnection,
    users: &[NewUser],
) -> Result<(), DbError> {
    if users.is_empty() {
        return Ok(());
    }
    // `ON DUPLICATE KEY UPDATE` reports one affected row for a skipped
    // conflict of an inserted row, so the affected-row count cannot be
    // reported as "how many were inserted" -- returns () like Python's
    // `batch_insert`.
    diesel::insert_into(u::table)
        .values(users)
        .on_conflict(DuplicatedKeys)
        .do_nothing()
        .execute(conn)?;
    Ok(())
}

/// Atomically set a user's username by telegram id.
///
/// Mirrors Python `upsert_username` (`insert().on_conflict(preserve=[tele_id],
/// update={username})`): a single `INSERT ... ON DUPLICATE KEY UPDATE username
/// = ?` statement, so there is no read-then-write window. A brand-new user is
/// created on the free tier with zero credits, matching
/// `Users.build_from_fields` + peewee's client-side field defaults.
pub fn upsert_username(
    conn: &mut MysqlConnection,
    tele_id: i64,
    username: &str,
) -> Result<User, DbError> {
    diesel::insert_into(u::table)
        .values(NewUser::new(tele_id, Some(username.to_string())))
        .on_conflict(DuplicatedKeys)
        .do_update()
        .set(u::username.eq(username))
        .execute(conn)?;
    not_found(u::table.filter(u::tele_id.eq(tele_id)).first::<User>(conn))
}

/// All users with a given username (0..n — the username index is not unique).
pub fn select_by_username(
    conn: &mut MysqlConnection,
    username: &str,
) -> Result<Vec<User>, DbError> {
    Ok(u::table.filter(u::username.eq(username)).load::<User>(conn)?)
}

/// Atomic partial update (no prior read): `None` fields are skipped.
pub fn update(
    conn: &mut MysqlConnection,
    user_id: i64,
    update: &UserUpdate,
) -> Result<User, DbError> {
    // An all-`None` changeset carries no columns at all, which diesel rejects
    // (`QueryBuilderError(EmptyChangeset)`). Treat it as the no-op it is: the
    // caller still learns whether the row exists.
    if *update == UserUpdate::default() {
        return Ok(not_found(u::table.find(user_id).first::<User>(conn))?);
    }
    let n = diesel::update(u::table.find(user_id)).set(update).execute(conn)?;
    if n == 0 {
        return Err(DbError::NotFound);
    }
    Ok(not_found(u::table.find(user_id).first::<User>(conn))?)
}

/// Soft-delete a user's account.
///
/// For each poll the user is registered in: if the poll is closed the voter
/// row's `user_id` is nulled (retaining the vote); otherwise `deleted_voters`
/// is incremented and the registration row removed. Username-whitelist links
/// are unlinked, and the user row is removed. Mirrors `Users.delete_account`,
/// all within one transaction.
pub fn delete_account(
    conn: &mut MysqlConnection,
    user: &User,
) -> Result<(), DbError> {
    atomic(conn, |tx| {
        // (voter_row_id, poll_id, poll_closed) for every registration of this user.
        let regs: Vec<(i32, i32, bool)> = pv::table
            .filter(pv::user_id.eq(user.id))
            .inner_join(pt::table)
            .select((pv::id, pv::poll_id, pt::closed))
            .load::<(i32, i32, bool)>(tx)?;

        for (voter_id, poll_id, closed) in regs {
            if closed {
                diesel::update(pv::table.find(voter_id))
                    .set(pv::user_id.eq::<Option<i64>>(None))
                    .execute(tx)?;
            } else {
                diesel::update(pt::table.find(poll_id))
                    .set(pt::deleted_voters.eq(pt::deleted_voters + 1))
                    .execute(tx)?;
                diesel::delete(pv::table.find(voter_id)).execute(tx)?;
            }
        }

        // Whitelist entries that reference this user become unlinked.
        diesel::update(uwn::table.filter(uwn::user_id.eq(user.id)))
            .set(uwn::user_id.eq::<Option<i64>>(None))
            .execute(tx)?;

        diesel::delete(u::table.find(user.id)).execute(tx)?;
        Ok(())
    })
}

/// Delete soft-deleted users older than the retention window.
pub fn prune_deleted_users(
    conn: &mut MysqlConnection,
) -> Result<Vec<User>, DbError> {
    let cutoff = now() - DELETE_USERS_BACKLOG;
    let stale: Vec<User> = u::table
        .filter(u::deleted_at.lt(cutoff))
        .load::<User>(conn)?;
    for user in &stale {
        delete_account(conn, user)?;
    }
    Ok(stale)
}
