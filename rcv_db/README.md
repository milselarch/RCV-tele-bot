# rcv_db

Rust port of the rcv_bot database layer (python peewee → diesel/MySQL,
targeting MariaDB for deployment).

Query functions are free functions taking `&mut MysqlConnection` as their
first argument, mirroring the python module-level helpers; everything is
re-exported through `rcv_db::prelude`.

## Module map

| python | rust |
|---|---|
| `database/users.py::Users` | `users.rs` — `get_by_tele_id`, `select_by_username`, `get_or_create_by_tele_id`, `upsert_username`, `update`, `batch_insert`, `delete_account`, `prune_deleted_users` |
| `database/payments.py::Payments` | `payments.rs` — `create`, `get`, `update`, `prune_expired`, `list_by_user` |
| `database/payments.py::SupportTickets` | `payments.rs` — `create_support_ticket`, `get_support_ticket`, `list_support_tickets` |
| `database/callback_context_state.py` | `contexts.rs` — `callback_get`, `callback_save_state`, `callback_delete_context`, `prune_expired_callback_contexts` |
| `database/message_context_state.py` | `contexts.rs` — `message_get`, `message_save_state`, `message_delete_context`, `prune_expired_message_contexts` |
| `database/database.py::Polls` | `polls.rs` — `create`, `create_many`, `get`, `get_is_closed`, `get_as_creator`, `read_poll_metadata`, `owned_polls`, `count_polls_created`, `update`, `set_closed`, `set_poll_status`, `delete_owned`, `bump_num_voters`, `bump_num_votes`, `bump_deleted_voters` |
| `database/database.py::ChatWhitelist` | `whitelists.rs` — `get_or_create`, `is_whitelisted`, `get`, `batch_insert` |
| `database/database.py::UsernameWhitelist` | `whitelists.rs` — `usernamewhitelist_batch_insert`, `username_get`, `set_user_id`, `usernames_for_poll`, `rows_for_poll` |
| `database/database.py::PollOptions` | `vote_rows.rs` — `options_for_poll`, `option_get`, `options_batch_insert` |
| `database/database.py::PollVoters` | `vote_rows.rs` — `poll_voter_get_or_create`, `poll_voter_get`, `voters_for_poll`, `voters_batch_insert`, `mark_voted`, `has_voted` |
| `database/database.py::VoteRankings` | `vote_rows.rs` — `insert_rankings`, `clear_rankings_for_poll_voter`, `rankings_for_poll`, `cast_vote` |
| `database/database.py::PollWinners` | `vote_rows.rs` — `read_poll_winner_id`, `save_poll_winner`, `delete_winner_for_poll` |
| `bot.py::_set_poll_status` | `polls.rs::set_poll_status` (clear winner + flip `closed`, atomically) |
| `database/subscription_tiers.py` | `types.rs::SubscriptionTiers` (+ `max_voters()` / `max_polls()`) |
| `helpers/constants.py` | `constants.rs` |
| `database/db_helpers.py` (`BaseModel`, `get_or_create`, …) | `models.rs` value structs + the per-module `get_or_create*` fns |
| `db.atomic()` | `connection::atomic(conn, \|tx\| { … })` |
| `Polls`/`PollVoter` table layout | `schema.rs` (diesel `table!` macros, mirrors the migrations) |

Mapping rules:

- peewee `DoesNotExist` → `Err(DbError::NotFound)`; every other diesel error
  stays a `DbError::Database`, so a dropped connection never masquerades as
  "no row".
- `build_from_fields(...)` → plain value structs (`NewUser`, `NewPoll`, …);
  every `NOT NULL` column without a DB default is a field on them, so strict
  mode can never reject an insert.
- `get_or_create()` → `get_or_create*` fns returning `(row, created)`.
- `update({...}).where(...)` → `update(conn, id, &XUpdate { .. })`; only `Some`
  fields are written, `None` means "leave alone", and the nullable columns
  (`users.deleted_at`, `users.username`, `payments.refunded_at`,
  `pollwinners.option_id`) use `Option<Option<T>>` so `Some(None)` clears them.
- counter increments (`F()` expressions) → `bump_*` helpers issuing a single
  `SET col = col + 1`, never a read-modify-write.
- `db.atomic()` blocks → `connection::atomic(conn, |tx| { … })`, rollback on `Err`.

## Build

The mysql driver links `libmysqlclient` dynamically; a static link does not run
on this musl host.

```
apt-get install -y mariadb-dev
export RUSTFLAGS="-C target-feature=-crt-static"

cargo check
cargo test            # unit tests only, no database needed
```

## Integration tests

```
RCV_DB_TEST_URL='mysql://rcv:rcv@127.0.0.1:3307/rcv_test' cargo test --test integration
```

The suite **fails** if `RCV_DB_TEST_URL` is unset (a skipped run must not look
like a passing build) and refuses any database whose name does not contain
`test`, since it drops and recreates every table.

The schema comes from `tests/production_schema.sql`, a `mysqldump --no-data` of
a MariaDB instance whose tables were created by the real python path
(`setup.py::initialize_db` → `create_tables(get_tables(), safe=True)` after
migrations 001/002). It is the production DDL, not a DDL this crate invented,
so column names, nullability, index and FK layout are exercised exactly as
deployed. Regenerate it from the python side rather than editing by hand.

Coverage (28 tests) targets the defects found during review rather than only
happy paths: strict-mode inserts with no DB defaults, `num_active_voters`,
tie-vs-not-computed winner storage, ranking order
(`poll_voter_id, ranking`) that `PyVotesCounter` relies on, `cast_vote`
atomicity, the `delete_account` cascade over open/closed polls, all four prune
cutoffs, `utf8mb4` round-trips, and the callback/message context tables being
distinct.

## Local test environment (this VM)

MariaDB 11.4 runs from `/tmp/mysqltest` (socket
`/tmp/mysqltest/run/mysqld.sock`, port 3307). `peewee_truth` holds the schema
created by the python bootstrap; `rcv_test` is the scratch database for the
Rust suite.

```
mariadb-install-db --datadir=/tmp/mysqltest/data
mariadbd --datadir=/tmp/mysqltest/data --socket=/tmp/mysqltest/run/mysqld.sock \
  --port=3307 --skip-networking=0 &
mariadb --socket=/tmp/mysqltest/run/mysqld.sock -uroot -e "
  CREATE DATABASE peewee_truth; CREATE DATABASE rcv_test;
  CREATE USER 'rcv'@'127.0.0.1' IDENTIFIED BY 'rcv';
  GRANT ALL ON *.* TO 'rcv'@'127.0.0.1';"
```

`--skip-networking=0` is required: `my.cnf.d/mariadb-server.cnf` disables TCP by
default, and the tests connect over `127.0.0.1`.

The rust toolchain lives at `/workspace/.toolchain` and its binaries are not on
`PATH`; invoke the concrete toolchain bin directly (the rustup shim cannot pick
a default version here):

```
RUSTUP_HOME=/workspace/.toolchain/rustup \
CARGO_HOME=/workspace/.toolchain/cargo \
PATH=/workspace/.toolchain/rustup/toolchains/stable-x86_64-unknown-linux-musl/bin:$PATH \
RUSTFLAGS='-C target-feature=-crt-static' \
RCV_DB_TEST_URL='mysql://rcv:rcv@127.0.0.1:3307/rcv_test' \
cargo test --offline
```

## Known gaps

- No connection pooling: `r2d2` is an optional, feature-gated diesel dependency
  that this crate does not enable. MariaDB's `wait_timeout` will eventually
  sever an idle `MysqlConnection`; callers that hold one for a long time must
  reconnect. Python papers over this with peewee's `Proxy` auto-reconnect.
- `connection::now()` is UTC. Timestamps are compared against database values,
  so the database host must also run in UTC — otherwise the 2-hour
  `DELETE_CONTEXTS_BACKLOG` cutoff is off by the host's UTC offset.
- Timestamps are truncated to whole seconds before being sent, matching the
  `DATETIME` (not `DATETIME(6)`) columns.
