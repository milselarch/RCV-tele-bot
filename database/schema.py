"""
Schema bootstrap, legacy-database upgrades and whole-table maintenance.

`database/schema.sql` is the single source of truth for the DDL: it is what
`initialize_db()` applies at startup, what the rust integration tests replay
against `rcv_db`, and what the test harness truncates between cases.

Databases created before the rust port are brought up to that DDL by
`upgrade_legacy_schema()`, which `initialize_db()` runs on every start. Both
halves are idempotent, so an up-to-date database pays only for an `ALTER TABLE`
that changes nothing.
"""

from __future__ import annotations

import pathlib
from urllib.parse import quote

from database import backend

SCHEMA_PATH = pathlib.Path(__file__).with_name("schema.sql")

# child tables first: truncation and FK-safe deletes must not trip a constraint
TABLES = (
    "voterankings",
    "pollwinners",
    "pollvoters",
    "polloptions",
    "usernamewhitelist",
    "chatwhitelist",
    "payments",
    "supporttickets",
    "callbackcontextstate",
    "messagecontextstate",
    "polls",
    "users",
)

DEFAULT_PORT = 3306

#: Fix-ups for databases created by the pre-port (peewee) schema.
#:
#: * `users_tele_id` / `users_username` are what the rust upserts need. The
#:   legacy dump only has `PRIMARY KEY (id)`, and without the unique key on
#:   `tele_id` the `ON DUPLICATE KEY` paths silently insert a second row per
#:   telegram id instead of updating the existing one.
#: * `polls.close_time` was a `NOT NULL` column whose python default was
#:   `None`, so old deployments wrote the zero date. Diesel/chrono cannot
#:   deserialize `0000-00-00 00:00:00`, which makes every poll read fail, so
#:   those rows are given the same nominal one-day window new polls use
#:   (`DEFAULT_POLL_WINDOW` in `helpers/chat_contexts.py`).
#:
#: Both statements are idempotent (`IF NOT EXISTS`, and the `UPDATE` matches
#: nothing once repaired), so this can run on every startup.
LEGACY_SCHEMA_UPGRADES = """
ALTER TABLE `users`
  ADD UNIQUE KEY IF NOT EXISTS `users_tele_id` (`tele_id`),
  ADD KEY IF NOT EXISTS `users_username` (`username`);
UPDATE `polls`
  SET `close_time` = DATE_ADD(`open_time`, INTERVAL 1 DAY)
  WHERE `close_time` = '0000-00-00 00:00:00';
"""


def schema_sql() -> str:
    return SCHEMA_PATH.read_text(encoding="utf-8")


def build_url(
    name: str,
    user: str,
    password: str,
    host: str = "localhost",
    port: int = DEFAULT_PORT,
) -> str:
    """
    Assemble a `mysql://` DSN from the config fields.

    User, password and database name are percent-encoded so credentials with
    `@ : / # ? & = + $ , ;` or non-ASCII characters cannot corrupt the DSN.
    """
    return (
        f"mysql://{quote(user, safe='')}:{quote(password, safe='')}"
        f"@{host}:{int(port)}/{quote(name, safe='')}"
    )


def upgrade_legacy_schema() -> None:
    """
    Bring a pre-port database up to the current schema (idempotent).

    Adds the `users` keys the rust upserts rely on and repairs legacy zero
    `polls.close_time` values; see `LEGACY_SCHEMA_UPGRADES` for why each one
    exists. A database created from `database/schema.sql` is already correct,
    so the statements are no-ops there.
    """
    backend.execute_batch(sql=LEGACY_SCHEMA_UPGRADES)


def initialize_db(db_config, url: str | None = None) -> None:
    """
    Open the connection pool, create any missing tables, upgrade legacy ones.

    Idempotent: the pool is created once per process, every statement in
    `database/schema.sql` is `CREATE TABLE IF NOT EXISTS`, and
    `upgrade_legacy_schema()` only changes a database that predates the rust
    port.
    """
    if url is None:
        url = build_url(
            name=db_config.name,
            user=db_config.user,
            password=db_config.password,
            host=getattr(db_config, "host", "localhost"),
            port=getattr(db_config, "port", None) or DEFAULT_PORT,
        )
    backend.init(url=url)
    backend.execute_batch(sql=schema_sql())
    upgrade_legacy_schema()


def truncate_all() -> None:
    """
    Empty every table, resetting auto-increment counters.

    Test isolation only (the harness calls it between cases): bot code never
    wipes the database. `FOREIGN_KEY_CHECKS` is disabled for the duration so
    the truncation order does not matter.
    """
    statements = ["SET FOREIGN_KEY_CHECKS = 0"]
    statements += [f"TRUNCATE TABLE `{table}`" for table in TABLES]
    statements.append("SET FOREIGN_KEY_CHECKS = 1")
    backend.execute_batch(sql=";\n".join(statements) + ";")
