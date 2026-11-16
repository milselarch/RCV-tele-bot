
//! Operations for the `users` table — port of `database/users.py`.

use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use crate::models::{NewUser, Poll, User, UserUpdate};
use crate::schema::users as user_tbl;
use crate::Result;

/// `Users.get_from_tele_id(tele_id)` → `Result[Users, DoesNotExist]`
pub fn get_by_tele_id(
    conn: &mut MysqlConnection,
    tele_id: i64,
) -> Result<User> {
    user_tbl::table
        .filter(user_tbl::tele_id.eq(tele_id))
        .first::<User>(conn)
        .or_else(|_| Err(crate::errors::DbError::NotFound))
}

/// `Users.select().where(cls.username == username)` — note the index is
/// NOT unique (see `users_username_idx` / `Users.Meta.indexes`).
pub fn select_by_username(
    conn: &mut MysqlConnection,
    username: &str,
) -> Result<Vec<User>> {
    Ok(user_tbl::table
        .filter(user_tbl::username.eq(username))
        .load::<User>(conn)?)
}

/// `Users.build_from_fields(tele_id=..., username=...)
/// .get_or_create()` — bot.py `--set-username`, chat_contexts
/// registration flow. Returns `(user, created)`.
pub fn get_or_create_by_tele_id(
    conn: &mut MysqlConnection,
    tele_id: i64,
    username: Option<String>,
) -> Result<(User, bool)> {
    match get_by_tele_id(conn, tele_id) {
        Ok(user) => Ok((user, false)),
        Err(crate::errors::DbError::NotFound) => {
            diesel::insert_into(user_tbl::table)
                .values((
                    user_tbl::tele_id.eq(tele_id),
                    user_tbl::username.eq(username),
                ))
                .execute(conn)?;
            Ok((get_by_tele_id(conn, tele_id)?, true))
        }
        Err(other) => Err(other),
    }
}

/// `Users.build_from_fields(tele_id=..., username=...).insert()
/// .on_conflict(preserve=[tele_id], update={username})`
/// (bot.py `--set-username ... --force`).
pub fn upsert_username(
    conn: &mut MysqlConnection,
    tele_id: i64,
    username: &str,
) -> Result<()> {
    match get_by_tele_id(conn, tele_id) {
        Ok(u) => {
            diesel::update(user_tbl::table.find(u.id))
                .set(user_tbl::username.eq(username))
                .execute(conn)?;
        }
        Err(_) => {
            diesel::insert_into(user_tbl::table)
                .values((
                    user_tbl::tele_id.eq(tele_id),
                    user_tbl::username.eq(username),
                ))
                .execute(conn)?;
        }
    }
    Ok(())
}

/// `Users.build_from_fields(id=X).update(**fields)` — only fields set to
/// `Some` in `update` overwrite the stored values.
pub fn update(
    conn: &mut MysqlConnection,
    user_id: i64,
    update: &UserUpdate,
) -> Result<()> {
    let cur = user_tbl::table
        .find(user_id)
        .first::<User>(conn)
        .or_else(|_| Err(crate::errors::DbError::NotFound))?;

    let (username, credits, tier, deleted_at) = (
        update.username.clone().unwrap_or_else(|| cur.username.clone()),
        update.credits.unwrap_or(cur.credits),
        update.subscription_tier.unwrap_or(cur.subscription_tier),
        update
            .deleted_at
            .clone()
            .unwrap_or_else(|| cur.deleted_at.clone()),
    );

    diesel::update(user_tbl::table.find(user_id))
        .set((
            user_tbl::username.eq(username),
            user_tbl::credits.eq(credits),
            user_tbl::subscription_tier.eq(tier),
            user_tbl::deleted_at.eq(deleted_at),
        ))
        .execute(conn)?;
    Ok(())
}

/// `Users.rows.batch_insert(...).on_conflict_ignore().execute()`
/// (helpers/chat_contexts.py bulk registration) — duplicates on the
/// unique `tele_id` are ignored.
pub fn batch_insert(conn: &mut MysqlConnection, rows: &[NewUser]) -> Result<()> {
    if rows.is_empty() {
        return Ok(());
    }
    // Skip rows whose `tele_id` already exists (the python version
    // `on_conflict_ignore`s on the unique `tele_id`).
    let existing: Vec<i64> = user_tbl::table
        .select(user_tbl::tele_id)
        .load(conn)?;
    let fresh: Vec<NewUser> = rows
        .iter()
        .filter(|r| !existing.contains(&r.tele_id))
        .map(|r| NewUser {
            tele_id: r.tele_id,
            username: r.username.clone(),
            credits: r.credits,
            subscription_tier: r.subscription_tier,
        })
        .collect();
    if fresh.is_empty() {
        return Ok(());
    }
    diesel::insert_into(user_tbl::table)
        .values(fresh)
        .execute(conn)?;
    Ok(())
}

/// `database/users.py::Users.delete_account` —
///
/// 1. delete all polls created by the user
///    (`Polls.delete().where(creator == user_id)`; FK cascades take the
///    voters/options/rankings of those polls),
/// 2. for each `pollvoters` row of the user:
///      - poll **closed** → decouple: set `user_id = NULL`
///      - poll open → delete the row and bump `polls.deleted_voters`,
/// 3. delete the user row.
///
/// All inside one transaction (`db.atomic()` in the python code).
pub fn delete_account(
    conn: &mut MysqlConnection,
    user: &User,
) -> Result<()> {
    crate::connection::atomic(conn, |tx| {
        use crate::schema::{polls as pt, pollvoters as pvt};

        // 1. delete polls owned by the user
        diesel::delete(pt::table.filter(pt::creator_id.eq(user.id)))
            .execute(tx)?;

        // 2. registrations in other users' polls
        let registrations: Vec<(i32, i32, bool)> = pvt::table
            .inner_join(pt::table.on(pt::id.eq(pvt::poll_id)))
            .filter(pvt::user_id.eq(Some(user.id)))
            .select((pvt::id, pt::id, pt::closed))
            .load::<(i32, i32, bool)>(tx)?;

        for (poll_voter_id, poll_id, closed) in registrations {
            if closed {
                diesel::update(pvt::table.find(poll_voter_id))
                    .set(pvt::user_id.eq::<Option<i64>>(None))
                    .execute(tx)?;
            } else {
                diesel::update(pt::table.find(poll_id))
                    .set(pt::deleted_voters.eq(pt::deleted_voters + 1))
                    .execute(tx)?;
                diesel::delete(pvt::table.find(poll_voter_id))
                    .execute(tx)?;
            }
        }

        // 3. actually remove the user from the database
        if diesel::delete(user_tbl::table.find(user.id)).execute(tx)? == 0 {
            return Err(crate::errors::DbError::NotFound);
        }
        Ok(())
    })
}

/// `Users.prune_deleted_users` — hard-delete users whose `deleted_at`
/// is older than [`crate::constants::DELETE_USERS_BACKLOG`] (28 days),
/// using [`delete_account`] for each.
pub fn prune_deleted_users(conn: &mut MysqlConnection) -> Result<()> {
    use crate::constants::DELETE_USERS_BACKLOG;

    let cutoff = crate::connection::now()
        .checked_sub_signed(DELETE_USERS_BACKLOG)
        .expect("cutoff within datetime range");

    let stale = user_tbl::table
        .filter(user_tbl::deleted_at.is_not_null())
        .filter(user_tbl::deleted_at.le(cutoff))
        .load::<User>(conn)?;

    for user in &stale {
        delete_account(conn, user)?;
    }
    Ok(())
}

/// `Users.get_owned_polls()` / `Polls.get_owned_polls(user_id)`
pub fn owned_polls(
    conn: &mut MysqlConnection,
    user_id: i64,
) -> Result<Vec<Poll>> {
    crate::polls::owned_polls(conn, user_id)
}
