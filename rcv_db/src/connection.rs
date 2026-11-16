//! Connection setup — equivalent of `database/setup.py`
//! (`initialize_db` → [`create_tables`]) plus the transaction helper
//! mirroring `db.atomic()`.
//!
//! Diesel 2 transactions are managed *on the connection*
//! (`conn.transaction`), so every function in this crate uniformly
//! takes `&mut MysqlConnection`; nesting a closure inside another
//! transaction becomes a savepoint automatically.

use chrono::NaiveDateTime;
use diesel::mysql::MysqlConnection;
use diesel::prelude::*;

use crate::Result;

/// Open a connection from a DSN (`DATABASE_URL` style):
/// `mysql://user:pass@host:3306/dbname`
pub fn connect_url(url: &str) -> Result<MysqlConnection> {
    MysqlConnection::establish(url)
        .map_err(|e| crate::errors::DbError::Query(e.to_string()))
}

/// Convenience constructor for a host/user/pass/dbname quad
/// (mirrors docker-compose: host `mariadb.rcv-bot`, user `rcv_bot`,
/// db `rcv-bot`).
pub fn connect(
    host: &str,
    user: &str,
    password: &str,
    dbname: &str,
) -> Result<MysqlConnection> {
    let mut url = String::from("mysql://");
    url.push_str(&urlencoding(user));
    if !password.is_empty() {
        url.push(':');
        url.push_str(&urlencoding(password));
    }
    url.push_str("@");
    url.push_str(host);
    url.push_str("/");
    url.push_str(dbname);
    connect_url(&url)
}

fn urlencoding(s: &str) -> String {
    s.bytes()
        .map(|b| match b as char {
            '@' | ':' | '/' | '\\' | '%' | ' ' => {
                format!("%{b:02X}")
            }
            c => c.to_string(),
        })
        .collect()
}

/// `datetime.datetime.now()` equivalent used by the python layer for
/// timestamps and cutoffs (naive wall-clock time, UTC).
pub fn now() -> NaiveDateTime {
    chrono::Utc::now().naive_utc()
}

/// Equivalent of `database.setup.initialize_db` (peewee
/// `create_tables(..., safe=True)` + migrations 001/002): create all 12
/// business tables (plus unique indexes, FKs and the
/// `voterrankings.special_value < 0` CHECK) if they do not exist.
///
/// Note: the `typedmodel` helper table present in the 001 migration is
/// an artifact of the abstract `TypedModel` peewee base and holds no
/// data; the python layer never uses it, so it is intentionally skipped.
pub fn create_tables(conn: &mut MysqlConnection) -> Result<()> {
    use diesel::mysql::Mysql;
    for stmt in TABLE_DDL {
        diesel::sql_query(stmt.to_string()).execute(conn)?;
    }
    let _ = Mysql; // document backend
    Ok(())
}

/// `db.atomic()` — run `f` in a transaction; commits on success, rolls
/// back on error. Mirrors `with db.atomic(): ...` in the python code
/// (including `return Err(...)` semantics: returning `Err` from `f`
/// aborts the transaction). Nesting inside another `atomic` block
/// uses SAVEPOINTs (diesel 2 behaviour), matching peewee's nested
/// `db.atomic()`.
pub fn atomic<F, T>(conn: &mut MysqlConnection, f: F) -> Result<T>
where
    F: FnOnce(&mut MysqlConnection) -> Result<T>,
{
    conn.transaction(|c| f(c)).map_err(crate::errors::DbError::from)
}

const TABLE_DDL: &[&str] = &[
    "CREATE TABLE IF NOT EXISTS `users` (
        `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `tele_id` BIGINT NOT NULL,
        `username` VARCHAR(255),
        `credits` INT NOT NULL,
        `subscription_tier` INT NOT NULL,
        `deleted_at` DATETIME
    )",
    "CREATE UNIQUE INDEX IF NOT EXISTS `users_tele_id_unq` ON `users` (`tele_id`)",
    "CREATE INDEX IF NOT EXISTS `users_username_idx` ON `users` (`username`)",

    "CREATE TABLE IF NOT EXISTS `polls` (
        `id` INTEGER NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `desc` TEXT NOT NULL,
        `close_time` DATETIME,
        `open_time` DATETIME NOT NULL,
        `closed` BOOLEAN NOT NULL,
        `vote_algorithm` SMALLINT NOT NULL,
        `open_registration` BOOLEAN NOT NULL,
        `auto_refill` BOOLEAN NOT NULL,
        `creator_id` BIGINT NOT NULL,
        `max_voters` INT NOT NULL,
        `num_voters` INT NOT NULL,
        `num_votes` INT NOT NULL,
        `deleted_voters` INT NOT NULL,
        CONSTRAINT `polls_creator_id_fk` FOREIGN KEY (`creator_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
    )",

    "CREATE TABLE IF NOT EXISTS `chatwhitelist` (
        `id` INTEGER NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `poll_id` INTEGER NOT NULL,
        `chat_id` BIGINT NOT NULL,
        `broadcasted` BOOLEAN NOT NULL,
        CONSTRAINT `chatwhitelist_poll_id_fk` FOREIGN KEY (`poll_id`) REFERENCES `polls`(`id`) ON DELETE CASCADE
    )",
    "CREATE UNIQUE INDEX IF NOT EXISTS `chatwhitelist_poll_id_chat_id_unq` ON `chatwhitelist` (`poll_id`, `chat_id`)",

    "CREATE TABLE IF NOT EXISTS `polloptions` (
        `id` INTEGER NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `poll_id` INTEGER NOT NULL,
        `option_name` VARCHAR(255) NOT NULL,
        `option_number` INT NOT NULL,
        CONSTRAINT `polloptions_poll_id_fk` FOREIGN KEY (`poll_id`) REFERENCES `polls`(`id`) ON DELETE CASCADE
    )",
    "CREATE INDEX IF NOT EXISTS `polloptions_poll_id_idx` ON `polloptions` (`poll_id`)",

    "CREATE TABLE IF NOT EXISTS `pollvoters` (
        `id` INTEGER NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `poll_id` INTEGER NOT NULL,
        `user_id` BIGINT,
        `voted` BOOLEAN NOT NULL,
        CONSTRAINT `pollvoters_poll_id_fk` FOREIGN KEY (`poll_id`) REFERENCES `polls`(`id`) ON DELETE CASCADE,
        CONSTRAINT `pollvoters_user_id_fk` FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
    )",
    "CREATE UNIQUE INDEX IF NOT EXISTS `pollvoters_poll_id_user_id_unq` ON `pollvoters` (`poll_id`, `user_id`)",

    "CREATE TABLE IF NOT EXISTS `voterrankings` (
        `id` INTEGER NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `poll_voter_id` INTEGER NOT NULL,
        `option_id` INTEGER,
        `special_value` INT,
        `ranking` INT NOT NULL,
        CONSTRAINT `voterrankings_poll_voter_id_fk` FOREIGN KEY (`poll_voter_id`) REFERENCES `pollvoters`(`id`) ON DELETE CASCADE,
        CONSTRAINT `voterrankings_option_id_fk` FOREIGN KEY (`option_id`) REFERENCES `polloptions`(`id`) ON DELETE CASCADE,
        CONSTRAINT `voterrankings_special_value_check` CHECK (`special_value` < 0)
    )",

    "CREATE TABLE IF NOT EXISTS `pollwinners` (
        `id` INTEGER NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `poll_id` INTEGER NOT NULL,
        `option_id` INTEGER,
        CONSTRAINT `pollwinners_poll_id_fk` FOREIGN KEY (`poll_id`) REFERENCES `polls`(`id`) ON DELETE CASCADE,
        CONSTRAINT `pollwinners_option_id_fk` FOREIGN KEY (`option_id`) REFERENCES `polloptions`(`id`) ON DELETE CASCADE
    )",

    "CREATE TABLE IF NOT EXISTS `payments` (
        `id` INTEGER NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `user_id` BIGINT NOT NULL,
        `telegram_payment_charge_id` VARCHAR(255) NOT NULL,
        `amount` INT NOT NULL,
        `paid` BOOLEAN NOT NULL,
        `processed` BOOLEAN NOT NULL,
        `invoice_payload` TEXT NOT NULL,
        `created_at` DATETIME NOT NULL,
        `refunded_at` DATETIME NULL,
        `refund_amount` INT NOT NULL
    )",

    "CREATE TABLE IF NOT EXISTS `supporttickets` (
        `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `info` TEXT NOT NULL,
        `is_payment_support` BOOLEAN NOT NULL,
        `resolved` BOOLEAN NOT NULL
    )",

    "CREATE TABLE IF NOT EXISTS `usernamewhitelist` (
        `id` INTEGER NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `username` VARCHAR(255) NOT NULL,
        `poll_id` INTEGER NOT NULL,
        `user_id` BIGINT,
        CONSTRAINT `usernamewhitelist_poll_id_fk` FOREIGN KEY (`poll_id`) REFERENCES `polls`(`id`) ON DELETE CASCADE,
        CONSTRAINT `usernamewhitelist_user_id_fk` FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
    )",
    "CREATE UNIQUE INDEX IF NOT EXISTS `usernamewhitelist_poll_id_username_unq` ON `usernamewhitelist` (`poll_id`, `username`)",

    "CREATE TABLE IF NOT EXISTS `callbackcontextstate` (
        `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `user_id` BIGINT NOT NULL,
        `chat_id` BIGINT NOT NULL,
        `context_type` VARCHAR(255) NOT NULL,
        `state` TEXT NOT NULL,
        `last_updated_at` DATETIME NOT NULL,
        CONSTRAINT `callbackcontextstate_user_id_fk` FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
    )",
    "CREATE UNIQUE INDEX IF NOT EXISTS `callbackcontextstate_user_id_chat_id_unq` ON `callbackcontextstate` (`user_id`, `chat_id`)",

    "CREATE TABLE IF NOT EXISTS `messagecontextstate` (
        `id` BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
        `user_id` BIGINT NOT NULL,
        `message_id` BIGINT NOT NULL,
        `context_type` VARCHAR(255) NOT NULL,
        `state` TEXT NOT NULL,
        `last_updated_at` DATETIME NOT NULL,
        CONSTRAINT `messagecontextstate_user_id_fk` FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
    )",
    "CREATE UNIQUE INDEX IF NOT EXISTS `messagecontextstate_user_id_message_id_unq` ON `messagecontextstate` (`user_id`, `message_id`)",
];
